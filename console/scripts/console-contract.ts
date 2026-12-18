/**
 * Read-only agent console style/provenance contract (ported from Morari DESIGN.md section 12; see upstream/README.md).
 *
 * Upstream files are pinned byte-for-byte (or as original + saved diff); local
 * files may only recombine class tokens that already exist in the saved
 * upstream originals, with no arbitrary values, inline styles or new CSS.
 * Dynamic geometry has one exit: numeric SVG attributes in the registered
 * latency and voice chart files, fed by the hash-pinned geometry module.
 * Media has one exception: the voice page's native audio player.
 */
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';

import { applyPatch } from 'diff';
import ts from 'typescript';

export interface ManifestFile {
	local: string | null;
	upstream: string;
	sha256: string;
	status: 'unmodified' | 'patched' | 'reference';
	patch?: string;
	reason?: string;
}

export interface Manifest {
	source: { repository: string; tag: string; commit: string; root: string; license: string; licenseSha256: string; notice: null };
	styleImports: { css: string[]; tsCss: string[]; packages: Record<string, string> };
	files: ManifestFile[];
}

const COMMIT = 'c7d8e31bfd0a2f85e67b6235bd44c09fce259106';
const CLASS_HELPERS = new Set(['cn', 'cva', 'clsx', 'twMerge']);
const MEDIA_TAGS = new Set(['img', 'audio', 'video', 'iframe', 'object', 'embed', 'script', 'style', 'source', 'canvas']);

/**
 * The geometry exit of Morari's latency and voice charts. hakkaGPT adopts no
 * chart, so no file may hold SVG geometry or a numeric exit (#16).
 */
export const GEOMETRY: { exit: string; sha256: string; charts: string[] } = { exit: '', sha256: '', charts: [] };
export const PLAYER = { file: 'src/console/voice/player.tsx', tag: 'audio' };
const PLAYER_ATTRIBUTES = new Set(['controls', 'preload', 'src', 'ref', 'key']);
const EXIT_ALIASES = new Set(['@/console/latency/geometry', '@/console/latency/geometry.ts']);

/**
 * Whether an import specifier in the file at `path` names the exit module at
 * `exit` (absolute, without extension): by its alias, or a relative path that
 * resolves to exactly that file.
 */
const namesExit = (path: string, specifier: string, exit: string) => EXIT_ALIASES.has(specifier) ||
	(specifier.startsWith('.') && resolve(dirname(path), specifier).replace(/\.ts$/, '') === exit);
const NUMERIC_EXITS = new Set(['bounded', 'ratio']);
const CHART_TAGS = new Set(['svg', 'g', 'rect', 'line', 'circle', 'text', 'tspan', 'title']);
// SVG-only element names; `a`, `title`, `style` and `script` are shared with HTML and handled elsewhere.
const SVG_TAGS = new Set(['svg', 'g', 'rect', 'line', 'circle', 'ellipse', 'path', 'polygon', 'polyline', 'text', 'tspan',
	'textPath', 'defs', 'use', 'symbol', 'marker', 'mask', 'clipPath', 'pattern', 'linearGradient', 'radialGradient', 'stop',
	'filter', 'foreignObject', 'image', 'desc', 'metadata', 'switch', 'view', 'set', 'animate', 'animateMotion',
	'animateTransform', 'mpath']);
// Members that write style, attributes or SVG geometry at runtime, or build elements outside JSX.
const STYLE_WRITERS = new Set(['style', 'cssText', 'setProperty', 'insertRule', 'adoptedStyleSheets', 'setAttribute',
	'setAttributeNS', 'attributeStyleMap', 'classList', 'baseVal', 'createElement', 'cloneElement', 'jsx', 'jsxs', 'jsxDEV',
	'innerHTML', 'outerHTML', 'insertAdjacentHTML']);
const NAME_LIMIT = 32;
const COMPARISONS = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken,
	ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.LessThanToken,
	ts.SyntaxKind.LessThanEqualsToken, ts.SyntaxKind.GreaterThanToken, ts.SyntaxKind.GreaterThanEqualsToken,
	ts.SyntaxKind.InstanceOfKeyword, ts.SyntaxKind.InKeyword]);
const UNKNOWN_NAME = '\0';
const isUnknownName = (name: string) => name.includes(UNKNOWN_NAME);
const isSvgTag = (tag: string) => SVG_TAGS.has(tag) || /^fe[A-Z]/.test(tag);
const NUMERIC_ATTRIBUTES = new Set(['x', 'y', 'width', 'height', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r']);
const PRESENTATION_ATTRIBUTES = new Set([...NUMERIC_ATTRIBUTES, 'viewBox', 'fill', 'stroke', 'strokeWidth', 'transform',
	'color', 'bgColor']);
const KEYWORD_ATTRIBUTES: Record<string, { allowed: RegExp; hint: string }> = {
	fill: { allowed: /^(currentColor|none)$/, hint: '"currentColor" or "none"' },
	stroke: { allowed: /^(currentColor|none)$/, hint: '"currentColor" or "none"' },
	preserveAspectRatio: { allowed: /^(none|x(Min|Mid|Max)Y(Min|Mid|Max)( (meet|slice))?)$/, hint: '"none" or an alignment keyword' },
	textAnchor: { allowed: /^(start|middle|end)$/, hint: 'one of start, middle, end' },
	dominantBaseline: { allowed: /^(auto|middle|central|hanging)$/, hint: 'one of auto, middle, central, hanging' },
	vectorEffect: { allowed: /^non-scaling-stroke$/, hint: '"non-scaling-stroke"' },
};
const PLAIN_ATTRIBUTES = new Set(['key', 'ref', 'id', 'role', 'tabIndex', 'focusable']);
const NUMBER = /^-?\d+(\.\d+)?$/;
const VIEW_BOX = /^\s*-?\d+(\.\d+)?(\s+-?\d+(\.\d+)?){3}\s*$/;

export const sha256 = (data: string | Buffer) => createHash('sha256').update(data).digest('hex');

export function originalPath(root: string, entry: ManifestFile): string {
	return join(root, 'upstream/original', entry.upstream.replace(/^examples\/web_ui\/frontend\//, ''));
}

function walk(dir: string): string[] {
	if (!existsSync(dir)) return [];
	return readdirSync(dir).flatMap((name) => {
		const path = join(dir, name);
		return statSync(path).isDirectory() ? walk(path) : [path];
	});
}

type Context = string;
interface ClassUse {
	tokens: string[];
	context: Context;
	analyzable: boolean;
	text: string;
	line: number;
}
interface StyleUse {
	context: Context;
	text: string;
	line: number;
}
interface Analysis {
	classUses: ClassUse[];
	styles: StyleUse[];
	media: { tag: string; line: number }[];
	cssImports: string[];
	/** SVG elements, and presentation attributes on any other element. */
	geometry: (StyleUse & { tag: string; attribute?: string })[];
	/** Chart-file rule violations; only filled when analysing a registered chart file. */
	chart: { line: number; message: string }[];
	/** Player rule violations; only filled when analysing the registered player file. */
	player: { line: number; message: string }[];
}

/** Collect static strings from an expression; `false` when part of it cannot be resolved. */
function staticStrings(node: ts.Expression, out: string[]): boolean {
	if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
		out.push(node.text);
		return true;
	}
	if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node))
		return staticStrings(node.expression, out);
	if (ts.isConditionalExpression(node))
		return staticStrings(node.whenTrue, out) && staticStrings(node.whenFalse, out);
	if (ts.isBinaryExpression(node) && (node.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken))
		return staticStrings(node.right, out);
	if (ts.isBinaryExpression(node) && (node.operatorToken.kind === ts.SyntaxKind.BarBarToken ||
		node.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken))
		return staticStrings(node.left, out) && staticStrings(node.right, out);
	if (node.kind === ts.SyntaxKind.NullKeyword || node.kind === ts.SyntaxKind.FalseKeyword ||
		(ts.isIdentifier(node) && node.text === 'undefined'))
		return true;
	if (ts.isArrayLiteralExpression(node)) return node.elements.every((e) => staticStrings(e as ts.Expression, out));
	if (ts.isObjectLiteralExpression(node)) {
		// cva variants / clsx objects: keys of clsx objects and all string values.
		return node.properties.every((p) => {
			if (ts.isPropertyAssignment(p)) {
				if (ts.isStringLiteral(p.name)) out.push(p.name.text);
				return staticStrings(p.initializer, out);
			}
			return false;
		});
	}
	if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && CLASS_HELPERS.has(node.expression.text))
		return node.arguments.every((a) => staticStrings(a, out));
	return false;
}

function contextOf(node: ts.Node): Context {
	let fn = '<module>';
	let tag = '';
	for (let cur: ts.Node | undefined = node.parent; cur; cur = cur.parent) {
		if (!tag && (ts.isJsxOpeningElement(cur) || ts.isJsxSelfClosingElement(cur))) tag = cur.tagName.getText();
		if ((ts.isFunctionDeclaration(cur) || ts.isVariableDeclaration(cur)) && cur.name) {
			fn = cur.name.getText();
			break;
		}
	}
	return `${fn}>${tag}`;
}

const isNumber = (node: ts.Expression) => ts.isNumericLiteral(node) || (ts.isPrefixUnaryExpression(node) &&
	node.operator === ts.SyntaxKind.MinusToken && ts.isNumericLiteral(node.operand));

/** Local names bound to the geometry exit's exports by a direct named import. */
function exitBindings(path: string, source: ts.SourceFile, exit: string): Map<string, string> {
	const bindings = new Map<string, string>();
	for (const statement of source.statements) {
		if (!ts.isImportDeclaration(statement) || !ts.isStringLiteral(statement.moduleSpecifier) ||
			!namesExit(path, statement.moduleSpecifier.text, exit)) continue;
		const named = statement.importClause?.namedBindings;
		if (named && ts.isNamedImports(named))
			for (const element of named.elements) bindings.set(element.name.text, (element.propertyName ?? element.name).text);
	}
	return bindings;
}

/**
 * `exit` is given only for a registered chart file: the absolute path of the
 * geometry exit module without its extension, the one module its exit
 * functions may come from.
 */
export function analyze(path: string, text: string, exit: string | null = null, player = false): Analysis {
	const chart = exit !== null;
	const source = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true,
		path.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
	const result: Analysis = { classUses: [], styles: [], media: [], cssImports: [], geometry: [], chart: [], player: [] };
	const line = (n: ts.Node) => source.getLineAndCharacterOfPosition(n.getStart()).line + 1;
	const exits = exit !== null ? exitBindings(path, source, exit) : new Map<string, string>();
	const exitCall = (expr: ts.Expression | undefined, names: Set<string>) => !!expr && ts.isCallExpression(expr) &&
		ts.isIdentifier(expr.expression) && names.has(exits.get(expr.expression.text) ?? '');
	// Registered chart elements: every attribute must be a listed geometry, keyword or non-style attribute.
	const checkChartElement = (element: ts.JsxOpeningLikeElement) => {
		const fail = (at: ts.Node, message: string) => result.chart.push({ line: line(at), message });
		for (const attribute of element.attributes.properties) {
			if (ts.isJsxSpreadAttribute(attribute)) {
				fail(attribute, 'spread attributes are not allowed on chart elements');
				continue;
			}
			const name = attribute.name.getText();
			const init = attribute.initializer;
			const expr = init && ts.isJsxExpression(init) ? init.expression : undefined;
			const literal = init && ts.isStringLiteral(init) ? init.text
				: expr && (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) ? expr.text : undefined;
			if (NUMERIC_ATTRIBUTES.has(name)) {
				const numeric = literal !== undefined ? NUMBER.test(literal) : !!expr && (isNumber(expr) || exitCall(expr, NUMERIC_EXITS));
				if (!numeric) fail(attribute, `${name} must be a numeric literal or a direct bounded()/ratio() call`);
			} else if (name === 'viewBox') {
				if (!(literal !== undefined ? VIEW_BOX.test(literal) : exitCall(expr, new Set(['viewBox']))))
					fail(attribute, 'viewBox must be four static numbers or a direct viewBox() call');
			} else if (Object.hasOwn(KEYWORD_ATTRIBUTES, name)) {
				if (literal === undefined || !KEYWORD_ATTRIBUTES[name].allowed.test(literal))
					fail(attribute, `${name} must be ${KEYWORD_ATTRIBUTES[name].hint}`);
			} else if (!(/className$/i.test(name) || name === 'style' || name === 'dangerouslySetInnerHTML' ||
				PLAIN_ATTRIBUTES.has(name) || /^(aria-|data-|on[A-Z])/.test(name)))
				// className, style and HTML injection are judged by the class and inline-style rules.
				fail(attribute, `attribute ${name} is not a registered chart attribute`);
		}
	};
	// The registered player: attributes from the list only, a blob URL made in this file as src, no children.
	let players = 0;
	/**
	 * Whether every value a name can hold is a blob URL made in this file: each declaration of it is
	 * `= URL.createObjectURL(…)`, or the state of `useState(null)` whose setter is only ever called with
	 * null or another such name. Any other declaration, assignment or use of the setter fails closed.
	 */
	const declarations: ts.VariableDeclaration[] = [];
	const identifiers: ts.Identifier[] = [];
	const collectNames = (node: ts.Node): void => {
		if (ts.isVariableDeclaration(node)) declarations.push(node);
		if (ts.isIdentifier(node)) identifiers.push(node);
		ts.forEachChild(node, collectNames);
	};
	collectNames(source);
	const isNull = (node: ts.Node | undefined) => node?.kind === ts.SyntaxKind.NullKeyword;
	const isBlobCall = (node: ts.Node | undefined) => !!node && ts.isCallExpression(node) && node.expression.getText() === 'URL.createObjectURL';
	// Any later write: plain or destructuring assignment, or a for…of / for…in target.
	const writes: ts.Node[] = [];
	const collectWrites = (node: ts.Node): void => {
		if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
			node.operatorToken.kind <= ts.SyntaxKind.LastAssignment) writes.push(node.left);
		if ((ts.isForOfStatement(node) || ts.isForInStatement(node)) && !ts.isVariableDeclarationList(node.initializer))
			writes.push(node.initializer);
		ts.forEachChild(node, collectWrites);
	};
	collectWrites(source);
	const assigned = (name: string) => writes.some((target) => targetNames(target).includes(name));
	const holdsBlobUrl = (name: string, seen: Set<string> = new Set()): boolean => {
		if (seen.has(name) || assigned(name)) return false;
		const own = declarations.filter((declaration) => boundNames(declaration.name).includes(name));
		return own.length > 0 && own.every((declaration) => {
			if (ts.isIdentifier(declaration.name)) return isBlobCall(declaration.initializer);
			const init = declaration.initializer;
			if (!ts.isArrayBindingPattern(declaration.name) || !init || !ts.isCallExpression(init) || init.expression.getText() !== 'useState' ||
				!(init.arguments.length === 0 || isNull(init.arguments[0]))) return false;
			const [state, setter, ...rest] = declaration.name.elements;
			if (rest.length || !state || !setter || !ts.isBindingElement(state) || !ts.isBindingElement(setter) ||
				state.initializer || setter.initializer || state.dotDotDotToken ||
				!ts.isIdentifier(state.name) || state.name.text !== name || !ts.isIdentifier(setter.name)) return false;
			const set = setter.name.text;
			return identifiers.filter((id) => id.text === set && id !== setter.name).every((id) => {
				const call = id.parent;
				if (!ts.isCallExpression(call) || call.expression !== id || call.arguments.length !== 1) return false;
				const [value] = call.arguments;
				return isNull(value) || (ts.isIdentifier(value) && holdsBlobUrl(value.text, new Set([...seen, name])));
			});
		});
	};
	const checkPlayerElement = (element: ts.JsxOpeningLikeElement) => {
		const fail = (at: ts.Node, message: string) => result.player.push({ line: line(at), message });
		if (++players > 1) fail(element, `only one <${PLAYER.tag}> is allowed in ${PLAYER.file}`);
		if (ts.isJsxOpeningElement(element) && ts.isJsxElement(element.parent) &&
			element.parent.children.some((child) => !ts.isJsxText(child) || child.text.trim()))
			fail(element, `<${PLAYER.tag}> may not have children`);
		for (const attribute of element.attributes.properties) {
			if (ts.isJsxSpreadAttribute(attribute)) {
				fail(attribute, `spread attributes are not allowed on <${PLAYER.tag}>`);
				continue;
			}
			const name = attribute.name.getText();
			const init = attribute.initializer;
			const expr = init && ts.isJsxExpression(init) ? init.expression : undefined;
			if (/^(aria-|on[A-Z])/.test(name)) continue;
			if (!PLAYER_ATTRIBUTES.has(name)) fail(attribute, `attribute ${name} is not allowed on <${PLAYER.tag}>`);
			else if (name === 'controls' && init && !(expr && expr.kind === ts.SyntaxKind.TrueKeyword))
				fail(attribute, 'controls must be on');
			else if (name === 'preload' && !(init && ts.isStringLiteral(init) && init.text === 'none'))
				fail(attribute, 'preload must be "none"');
			// A literal, template or computed address could point anywhere; only a name that can hold nothing but a
			// blob URL made in this file passes. Values from other files or data are a manual-review matter.
			else if (name === 'src' && !(expr && ts.isIdentifier(expr) && holdsBlobUrl(expr.text)))
				fail(attribute, 'src must be a blob URL made in this file with URL.createObjectURL');
		}
	};
	const addClass = (expr: ts.Expression, at: ts.Node) => {
		const strings: string[] = [];
		const analyzable = staticStrings(expr, strings);
		result.classUses.push({ tokens: strings.flatMap((s) => s.split(/\s+/).filter(Boolean)),
			context: contextOf(at), analyzable, text: expr.getText(), line: line(at) });
	};
	const restrictedTagNames = new Set<string>();
	// Scope is ignored on purpose: a name counts as every string any declaration of it may hold.
	const constants = new Map<string, string[]>();
	// Names with more candidate strings than the limit: treated as possibly naming anything forbidden.
	const overflowed = new Set<string>();
	/** Every member name an expression may spell: a literal, a concatenation or a string constant of this file. */
	const fold = (node: ts.Expression): string[] => {
		if (ts.isStringLiteralLike(node)) return [node.text];
		if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isSatisfiesExpression(node)) return fold(node.expression);
		if (ts.isIdentifier(node)) return overflowed.has(node.text) ? [UNKNOWN_NAME] : constants.get(node.text) ?? [];
		if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken)
			return fold(node.left).flatMap((left) => fold(node.right).map((right) => left + right));
		return [];
	};
	const memberNames = (name: ts.PropertyName | ts.BindingName): string[] =>
		ts.isComputedPropertyName(name) ? fold(name.expression)
			: ts.isIdentifier(name) || ts.isStringLiteralLike(name) ? [name.text] : [];
	/**
	 * True when an expression may yield an SVG or media tag: any string in it (object and array members
	 * included), or any name already restricted. Index and call arguments, functions, JSX, conditions and
	 * comparison operands are not tag values.
	 */
	const mayBeRestrictedTag = (node: ts.Node): boolean => {
		const restrictedString = (tag: string) => isSvgTag(tag) || MEDIA_TAGS.has(tag) || isUnknownName(tag);
		if (ts.isFunctionLike(node) || ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node)) return false;
		if (ts.isStringLiteralLike(node)) return restrictedString(node.text);
		if (ts.isIdentifier(node)) return restrictedTagNames.has(node.text) || fold(node).some(restrictedString);
		if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node) || ts.isCallExpression(node))
			return mayBeRestrictedTag(node.expression);
		if (ts.isPropertyAssignment(node)) return mayBeRestrictedTag(node.initializer);
		if (ts.isConditionalExpression(node)) return mayBeRestrictedTag(node.whenTrue) || mayBeRestrictedTag(node.whenFalse);
		if (ts.isTypeOfExpression(node) || (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.ExclamationToken)) return false;
		if (ts.isBinaryExpression(node)) {
			if (COMPARISONS.has(node.operatorToken.kind)) return false;
			if (fold(node).some(restrictedString)) return true;
		}
		return ts.forEachChild(node, (child) => mayBeRestrictedTag(child) || undefined) ?? false;
	};
	const boundNames = (name: ts.BindingName): string[] => ts.isIdentifier(name) ? [name.text]
		: name.elements.flatMap((element) => ts.isBindingElement(element) ? boundNames(element.name) : []);
	/** Names an assignment target may write: an identifier, the root of a member, or a destructuring pattern's parts. */
	const targetNames = (node: ts.Node): string[] => ts.isIdentifier(node) ? [node.text]
		: ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node) || ts.isParenthesizedExpression(node) ||
			ts.isSpreadElement(node) || ts.isSpreadAssignment(node) ? targetNames(node.expression)
		: ts.isArrayLiteralExpression(node) ? node.elements.flatMap(targetNames)
		: ts.isObjectLiteralExpression(node) ? node.properties.flatMap(targetNames)
		: ts.isShorthandPropertyAssignment(node) ? [node.name.text]
		: ts.isPropertyAssignment(node) ? targetNames(node.initializer)
		: ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken ? targetNames(node.left) : [];
	const restrict = (name: string) => {
		if (!restrictedTagNames.has(name)) {
			restrictedTagNames.add(name);
			grew = true;
		}
	};
	const collectStrings = (node: ts.Node): void => {
		// Declarations, defaults and assignments that may give a name an SVG or media tag.
		if ((ts.isVariableDeclaration(node) || ts.isParameter(node) || ts.isBindingElement(node)) &&
			node.initializer && mayBeRestrictedTag(node.initializer)) boundNames(node.name).forEach(restrict);
		if ((ts.isForOfStatement(node) || ts.isForInStatement(node)) && mayBeRestrictedTag(node.expression))
			(ts.isVariableDeclarationList(node.initializer)
				? node.initializer.declarations.flatMap((declaration) => boundNames(declaration.name))
				: targetNames(node.initializer)).forEach(restrict);
		if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
			node.operatorToken.kind <= ts.SyntaxKind.LastAssignment && mayBeRestrictedTag(node.right))
			targetNames(node.left).forEach(restrict);
		if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
			const known = constants.get(node.name.text) ?? [];
			// Bounded so names shared across scopes cannot feed each other's concatenations for ever: a string
			// too long to be a member or tag name is dropped, and a name with too many candidates fails closed.
			const values = [...new Set(fold(node.initializer))].filter((value) => value.length <= NAME_LIMIT && !known.includes(value));
			if (!overflowed.has(node.name.text) && (values.some(isUnknownName) || known.length + values.length > NAME_LIMIT)) {
				overflowed.add(node.name.text);
				grew = true;
			} else if (values.length && !overflowed.has(node.name.text)) {
				constants.set(node.name.text, [...known, ...values]);
				grew = true;
			}
		}
		ts.forEachChild(node, collectStrings);
	};
	// Repeat until stable so a constant may be declared after the code that reads it.
	let grew = true;
	while (grew) {
		grew = false;
		collectStrings(source);
	}
	const visit = (node: ts.Node): void => {
		if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier) && node.moduleSpecifier.text.endsWith('.css'))
			result.cssImports.push(node.moduleSpecifier.text);
		if (ts.isJsxAttribute(node)) {
			const name = node.name.getText();
			if (/className$/i.test(name)) {
				const init = node.initializer;
				if (!init) result.classUses.push({ tokens: [], context: contextOf(node), analyzable: false, text: name, line: line(node) });
				else if (ts.isStringLiteral(init)) addClass(init, node);
				else if (ts.isJsxExpression(init) && init.expression) addClass(init.expression, node);
				return;
			}
			if (name === 'style' || name === 'dangerouslySetInnerHTML')
				result.styles.push({ context: contextOf(node), text: node.getText(), line: line(node) });
		}
		// Runtime style injection outside JSX: element.style, cssText/setProperty,
		// createElement('style'|'link'|media) and constructed stylesheets.
		// Reached by member access, element access with a foldable name, destructuring or a named import.
		if ((ts.isPropertyAccessExpression(node) ? [node.name.text]
			: ts.isElementAccessExpression(node) ? fold(node.argumentExpression)
			: ts.isBindingElement(node) || ts.isImportSpecifier(node) ? memberNames(node.propertyName ?? node.name) : [])
			.some((name) => STYLE_WRITERS.has(name) || isUnknownName(name)))
			result.styles.push({ context: contextOf(node), text: node.getText(), line: line(node) });
		// A spread can carry style, geometry or presentation attributes the attribute rules cannot see.
		if (ts.isJsxSpreadAttribute(node))
			result.styles.push({ context: contextOf(node), text: node.getText(), line: line(node) });
		if (ts.isNewExpression(node) && node.expression.getText() === 'CSSStyleSheet')
			result.styles.push({ context: contextOf(node), text: node.getText(), line: line(node) });
		if (ts.isCallExpression(node) && node.expression.getText().endsWith('createElement') &&
			node.arguments[0] && ts.isStringLiteral(node.arguments[0]) &&
			(MEDIA_TAGS.has(node.arguments[0].text) || node.arguments[0].text === 'link' || isSvgTag(node.arguments[0].text)))
			result.media.push({ tag: node.arguments[0].text, line: line(node) });
		if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && MEDIA_TAGS.has(node.tagName.getText())) {
			if (player && node.tagName.getText() === PLAYER.tag) checkPlayerElement(node);
			else result.media.push({ tag: node.tagName.getText(), line: line(node) });
		}
		if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
			const tag = node.tagName.getText();
			// An SVG or media tag held in a variable would be an element the tag rules cannot see.
			if (restrictedTagNames.has(tag.split('.')[0])) result.media.push({ tag, line: line(node) });
			if (chart && CHART_TAGS.has(tag)) checkChartElement(node);
			else if (isSvgTag(tag)) result.geometry.push({ tag, context: contextOf(node), text: node.getText(), line: line(node) });
			else for (const attribute of node.attributes.properties)
				if (ts.isJsxAttribute(attribute) && PRESENTATION_ATTRIBUTES.has(attribute.name.getText()))
					result.geometry.push({ tag, attribute: attribute.name.getText(), context: contextOf(attribute),
						text: attribute.getText(), line: line(attribute) });
		}
		// A local declaration may not take over a name bound to the geometry exit.
		if ((ts.isVariableDeclaration(node) || ts.isBindingElement(node) || ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) ||
			(ts.isParameter(node) && !ts.isTypeNode(node.parent) && !ts.isMethodSignature(node.parent)) ||
			ts.isClassLike(node) || ts.isEnumDeclaration(node) || ts.isModuleDeclaration(node) || ts.isImportEqualsDeclaration(node) ||
			ts.isImportClause(node) || ts.isNamespaceImport(node)) && node.name && ts.isIdentifier(node.name) && exits.has(node.name.text))
			result.chart.push({ line: line(node), message: `${node.name.text} shadows the geometry exit` });
		if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && CLASS_HELPERS.has(node.expression.text)) {
			addClass(node, node);
			return;
		}
		if (ts.isVariableDeclaration(node) && node.initializer && /Class(Name)?$/.test(node.name.getText()))
			addClass(node.initializer, node);
		ts.forEachChild(node, visit);
	};
	visit(source);
	return result;
}

const isArbitrary = (token: string) => token.includes('[');

export function tokenPool(root: string, manifest: Manifest): Set<string> {
	const pool = new Set<string>();
	for (const entry of manifest.files) {
		if (!/\.tsx?$/.test(entry.upstream)) continue;
		const path = originalPath(root, entry);
		for (const use of analyze(path, readFileSync(path, 'utf8')).classUses) use.tokens.forEach((t) => pool.add(t));
	}
	return pool;
}

const keyed = (items: { context: string; text: string }[]) => items.map((i) => `${i.context}|${i.text}`);

function multisetSubset(sub: string[], sup: string[]): string[] {
	const counts = new Map<string, number>();
	sup.forEach((k) => counts.set(k, (counts.get(k) ?? 0) + 1));
	return sub.filter((k) => {
		const left = counts.get(k) ?? 0;
		counts.set(k, left - 1);
		return left <= 0;
	});
}

export function checkConsoleContract(root: string): string[] {
	const errors: string[] = [];
	const manifestPath = join(root, 'upstream/manifest.json');
	if (!existsSync(manifestPath)) return ['upstream/manifest.json is missing'];
	const manifest = JSON.parse(readFileSync(manifestPath, 'utf8')) as Manifest;
	const { source } = manifest;
	if (source.commit !== COMMIT || source.tag !== 'v2.0.8') errors.push(`source must be v2.0.8 at ${COMMIT}`);
	const license = join(root, source.license);
	if (!existsSync(license) || sha256(readFileSync(license)) !== source.licenseSha256)
		errors.push('upstream LICENSE missing or does not match its recorded hash');

	// 1-2. Provenance and byte/patch identity.
	const adopted = new Map<string, ManifestFile>();
	for (const entry of manifest.files) {
		const original = originalPath(root, entry);
		if (!existsSync(original)) {
			errors.push(`${entry.upstream}: saved original is missing`);
			continue;
		}
		const originalBytes = readFileSync(original);
		if (sha256(originalBytes) !== entry.sha256) errors.push(`${entry.upstream}: original does not match recorded sha256`);
		if (entry.status === 'reference') continue;
		if (!entry.local) {
			errors.push(`${entry.upstream}: adopted entry needs a local path`);
			continue;
		}
		adopted.set(entry.local, entry);
		const localPath = join(root, entry.local);
		if (!existsSync(localPath)) {
			errors.push(`${entry.local}: adopted file is missing`);
			continue;
		}
		const local = readFileSync(localPath);
		if (entry.status === 'unmodified') {
			if (!local.equals(originalBytes)) errors.push(`${entry.local}: differs from the pinned upstream original`);
			if (entry.patch) errors.push(`${entry.local}: unmodified file must not carry a patch`);
			continue;
		}
		if (!entry.patch || !existsSync(join(root, entry.patch))) {
			errors.push(`${entry.local}: patched file has no saved diff`);
			continue;
		}
		const patched = applyPatch(originalBytes.toString('utf8'), readFileSync(join(root, entry.patch), 'utf8'));
		if (patched === false || patched !== local.toString('utf8'))
			errors.push(`${entry.local}: is not the saved original plus its saved diff`);
	}

	// 3-5. Class tokens, arbitrary values, inline styles and style imports.
	const pool = tokenPool(root, manifest);
	const allowedTsCss = new Set(manifest.styleImports.tsCss);
	const files = [...walk(join(root, 'src')), ...walk(join(root, 'public')), join(root, 'index.html')]
		.filter((p) => existsSync(p));
	for (const path of files) {
		const rel = relative(root, path);
		const entry = adopted.get(rel);
		const text = readFileSync(path, 'utf8');
		if (!entry && !/\.tsx?$/.test(rel)) {
			errors.push(`${rel}: only TypeScript may be added locally (no new CSS, HTML, JSON or assets)`);
			continue;
		}
		if (rel.endsWith('.css')) {
			errors.push(...checkCss(rel, text, manifest));
			// CSS may only lose upstream lines through a patch, never gain values.
			if (entry?.status === 'patched' && entry.patch && existsSync(join(root, entry.patch)) &&
				readFileSync(join(root, entry.patch), 'utf8').split('\n').some((l) => l.startsWith('+') && !l.startsWith('+++')))
				errors.push(`${rel}: a CSS patch may only delete upstream lines`);
			continue;
		}
		if (!/\.tsx?$/.test(rel)) continue;
		const isChart = GEOMETRY.charts.includes(rel);
		const found = analyze(path, text, isChart ? resolve(root, GEOMETRY.exit).replace(/\.ts$/, '') : null, rel === PLAYER.file);
		for (const css of found.cssImports)
			if (!allowedTsCss.has(css)) errors.push(`${rel}: unregistered style import ${css}`);
		for (const use of found.classUses) {
			if (!use.analyzable && !entry) errors.push(`${rel}:${use.line}: class expression cannot be resolved to a finite token set`);
			for (const token of use.tokens) {
				if (!pool.has(token)) errors.push(`${rel}:${use.line}: class token "${token}" is not in the upstream token set`);
				else if (isArbitrary(token) && !entry) errors.push(`${rel}:${use.line}: arbitrary value "${token}" is not allowed in local files`);
			}
		}
		if (!entry) {
			for (const style of found.styles) errors.push(`${rel}:${style.line}: inline style/HTML injection is not allowed in local files`);
			for (const media of found.media) errors.push(`${rel}:${media.line}: <${media.tag}> is not allowed in local files`);
			for (const use of found.geometry) {
				if (use.attribute) errors.push(`${rel}:${use.line}: presentation attribute ${use.attribute} is not allowed in local files`);
				else if (isChart) errors.push(`${rel}:${use.line}: <${use.tag}> is not a registered chart element`);
				else errors.push(`${rel}:${use.line}: <${use.tag}> is only allowed in ${GEOMETRY.charts.join(' or ')}`);
			}
			for (const problem of [...found.chart, ...found.player]) errors.push(`${rel}:${problem.line}: ${problem.message}`);
			continue;
		}
		if (entry.status === 'patched') {
			const original = analyze(originalPath(root, entry), readFileSync(originalPath(root, entry), 'utf8'));
			const arbitrary = (a: Analysis) => a.classUses.flatMap((u) =>
				u.tokens.filter(isArbitrary).map((t) => ({ context: u.context, text: t })));
			for (const extra of multisetSubset(keyed(arbitrary(found)), keyed(arbitrary(original))))
				errors.push(`${rel}: arbitrary value moved or added by patch (${extra})`);
			// Upstream's own dynamic class expressions may stay in place; a patch may not add one.
			const unresolved = (a: Analysis) => a.classUses.filter((u) => !u.analyzable)
				.map((u) => ({ context: u.context, text: u.text }));
			for (const extra of multisetSubset(keyed(unresolved(found)), keyed(unresolved(original))))
				errors.push(`${rel}: patch adds a class expression that cannot be resolved (${extra})`);
			for (const extra of multisetSubset(keyed(found.styles), keyed(original.styles)))
				errors.push(`${rel}: inline style added or moved by patch (${extra})`);
			for (const extra of multisetSubset(found.media.map((m) => m.tag), original.media.map((m) => m.tag)))
				errors.push(`${rel}: media element added by patch (<${extra}>)`);
			for (const extra of multisetSubset(keyed(found.geometry), keyed(original.geometry)))
				errors.push(`${rel}: SVG or presentation attribute added or moved by patch (${extra})`);
		}
	}

	// No chart is adopted, so there is no geometry exit to pin (#16); one appearing is a contract change.
	if (existsSync(join(root, 'src/console/latency/geometry.ts'))) errors.push('src/console/latency/geometry.ts: no geometry exit is registered');

	// Dependencies are exact and style packages match the official lock.
	const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
	const versions: Record<string, string> = { ...pkg.dependencies, ...pkg.devDependencies };
	for (const [name, version] of Object.entries(versions))
		if (!/^\d+\.\d+\.\d+$/.test(version)) errors.push(`package.json: ${name} must be pinned exactly`);
	const lock = existsSync(join(root, 'bun.lock')) ? readFileSync(join(root, 'bun.lock'), 'utf8') : '';
	if (!lock) errors.push('bun.lock is missing');
	for (const [name, version] of Object.entries(manifest.styleImports.packages)) {
		if (versions[name] !== version) errors.push(`package.json: ${name} must be the official ${version}`);
		if (lock && !lock.includes(`"${name}@${version}"`)) errors.push(`bun.lock: ${name}@${version} is not locked`);
	}
	return errors;
}

function checkCss(rel: string, text: string, manifest: Manifest): string[] {
	const allowed = new Set(manifest.styleImports.css);
	return text.split('\n').filter((line) => /^\s*@(import|plugin|source)\b/.test(line))
		.map((line) => line.trim()).filter((line) => !allowed.has(line))
		.map((line) => `${rel}: unregistered style directive ${line}`);
}
