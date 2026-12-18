// Login and settings pages of the test site's guard (#19). No framework, no third-party code.
'use strict';

const MESSAGES = {
	wrong_password: '密碼不對。', // gitleaks:allow (an error message)
	wrong_code: '驗證碼不對或已用過，請等下一組。',
	wrong_setup: '密碼或設定碼不對。',
	no_second_step: '登入還沒設定好，請先完成首次設定。',
	second_step_expired: '已逾時，請重新輸入密碼。',
	passkey_unavailable: 'passkey 只能在本站正式網址使用。',
	passkey_failed: 'passkey 沒有通過，請改用驗證碼登入。',
	enroll_expired: '設定已逾時，請重新開始。',
	setup_closed: '已經設定過了，請直接登入。',
	last_second_step: '這是最後一種登入方式，請先新增別的。',
	login_required: '請先登入。',
	cross_site: '請從本站頁面操作。',
	server_error: '沒有完成，請再試一次。',
	not_found: '找不到這個項目，請重新整理。',
	network: '連不上伺服器，請檢查網路後再試一次。'
};
const CLIENT_ERRORS = {
	InvalidStateError: '這台裝置已有 passkey，直接用它登入。',
	NotAllowedError: '已取消或逾時，請再試一次。'
};

const $ = (id) => document.getElementById(id);
const show = (el, on = true) => { el.hidden = !on; };

function notice(text, kind = 'error') {
	const el = $('notice');
	el.textContent = text;
	el.className = `notice ${kind}`;
	el.hidden = !text;
}

function messageOf(result) {
	if (result.status === 429) {
		const minutes = Math.max(1, Math.ceil((result.retryAfter || 60) / 60));
		return `嘗試太多次，請 ${minutes} 分鐘後再試。`;
	}
	return MESSAGES[result.data && result.data.error] || MESSAGES.server_error;
}

async function call(path, body, method = 'POST') {
	try {
		const response = await fetch(path, {
			method,
			credentials: 'same-origin',
			headers: method === 'GET' ? {} : { 'Content-Type': 'application/json' },
			body: method === 'GET' ? undefined : JSON.stringify(body || {})
		});
		let data = {};
		if (response.status !== 204) {
			try { data = await response.json(); } catch { data = {}; }
		}
		return { ok: response.ok, status: response.status, data, retryAfter: Number(response.headers.get('Retry-After')) || 0 };
	} catch {
		return { ok: false, status: 0, data: { error: 'network' } };
	}
}

async function busy(button, work) {
	if (button) button.disabled = true;
	try { return await work(); } finally { if (button) button.disabled = false; }
}

// --- WebAuthn JSON <-> browser objects -------------------------------------------------------------
const fromB64 = (text) => {
	const pad = '='.repeat((4 - (text.length % 4)) % 4);
	const raw = atob(text.replace(/-/g, '+').replace(/_/g, '/') + pad);
	return Uint8Array.from(raw, (c) => c.charCodeAt(0)).buffer;
};
const toB64 = (buffer) => {
	let raw = '';
	for (const byte of new Uint8Array(buffer)) raw += String.fromCharCode(byte);
	return btoa(raw).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
};
const descriptors = (list) => (list || []).map((d) => ({ ...d, id: fromB64(d.id) }));

async function createPasskey(options) {
	const publicKey = {
		...options,
		challenge: fromB64(options.challenge),
		user: { ...options.user, id: fromB64(options.user.id) },
		excludeCredentials: descriptors(options.excludeCredentials)
	};
	const credential = await navigator.credentials.create({ publicKey });
	const response = credential.response;
	return {
		id: credential.id,
		rawId: toB64(credential.rawId),
		type: credential.type,
		authenticatorAttachment: credential.authenticatorAttachment || undefined,
		clientExtensionResults: credential.getClientExtensionResults(),
		response: {
			clientDataJSON: toB64(response.clientDataJSON),
			attestationObject: toB64(response.attestationObject),
			transports: typeof response.getTransports === 'function' ? response.getTransports() : []
		}
	};
}

async function usePasskey(options) {
	const publicKey = { ...options, challenge: fromB64(options.challenge), allowCredentials: descriptors(options.allowCredentials) };
	const credential = await navigator.credentials.get({ publicKey });
	const response = credential.response;
	return {
		id: credential.id,
		rawId: toB64(credential.rawId),
		type: credential.type,
		authenticatorAttachment: credential.authenticatorAttachment || undefined,
		clientExtensionResults: credential.getClientExtensionResults(),
		response: {
			clientDataJSON: toB64(response.clientDataJSON),
			authenticatorData: toB64(response.authenticatorData),
			signature: toB64(response.signature),
			userHandle: response.userHandle ? toB64(response.userHandle) : undefined
		}
	};
}

const webauthnReady = () => window.isSecureContext && typeof window.PublicKeyCredential === 'function';

function reportClientError(flow, error) {
	call('/guard/api/webauthn-error', { flow, name: (error && error.name) || 'other' });
	notice(CLIENT_ERRORS[error && error.name] || MESSAGES.passkey_failed);
}

// --- where to go after logging in ------------------------------------------------------------------
/** The page the login was asked for: a path on this site only. Browsers drop tabs and newlines from
 * addresses ("/\t/evil.example" is "//evil.example"), so any control character or backslash is refused and
 * the result must resolve to this very origin. */
function nextPath() {
	const raw = new URLSearchParams(location.search).get('next');
	if (!raw || !raw.startsWith('/') || /[\u0000-\u001f\u007f\\]/.test(raw)) return '/';
	let target;
	try { target = new URL(raw, location.origin); } catch { return '/'; }
	const path = target.pathname + target.search + target.hash;
	// Dot segments are resolved away ("/.//host" becomes "//host"): check what will actually be opened.
	if (target.origin !== location.origin || path.startsWith('//')) return '/';
	let plain;
	try { plain = decodeURIComponent(target.pathname).replace(/\/+/g, '/').toLowerCase(); } catch { return '/'; }
	return plain.startsWith('/guard/api') ? '/' : path;
}

// --- login page ------------------------------------------------------------------------------------
async function loginPage() {
	const state = await call('/guard/api/state', null, 'GET');
	if (!state.ok) { notice(messageOf(state)); return; }
	if (state.data.loggedIn) { location.replace(nextPath()); return; }
	if (new URLSearchParams(location.search).has('out')) notice('已登出。', 'ok');
	const passkeys = state.data.passkeyAvailable && webauthnReady();
	// First setup comes before any login: only its form shows until it is done.
	show($('setup'), state.data.setupOpen);
	show($('login-card'), !state.data.setupOpen);
	show($('passwordless'), passkeys && !state.data.setupOpen);
	(state.data.setupOpen ? $('setup-password') : $('password')).focus();

	const toPassword = (text) => {
		show($('password-form')); show($('totp-form'), false); show($('passkey-second'), false);
		show($('restart'), false); show($('passwordless'), passkeys && !state.data.setupOpen);
		$('password').value = '';
		$('password').focus();
		notice(text || '');
	};
	const loggedIn = () => location.replace(nextPath());
	const afterSecondStep = (result) => {
		if (result.ok) return loggedIn();
		if (result.data.error === 'second_step_expired') return toPassword(MESSAGES.second_step_expired);
		notice(messageOf(result));
	};

	$('password-form').addEventListener('submit', (event) => {
		event.preventDefault();
		const button = event.submitter;
		busy(button, async () => {
			const result = await call('/guard/api/login', { password: $('password').value });
			if (!result.ok) { notice(messageOf(result)); $('password').select(); return; }
			notice('');
			const steps = result.data.secondStep || [];
			show($('password-form'), false); show($('passwordless'), false); show($('restart'));
			show($('totp-form'), steps.includes('totp'));
			show($('passkey-second'), steps.includes('passkey') && result.data.passkeyAvailable && webauthnReady());
			(steps.includes('totp') ? $('totp') : $('passkey-second-button')).focus();
		});
	});

	$('totp-form').addEventListener('submit', (event) => {
		event.preventDefault();
		busy(event.submitter, async () => {
			const result = await call('/guard/api/login/totp', { code: $('totp').value });
			if (!result.ok) { $('totp').value = ''; $('totp').focus(); }
			afterSecondStep(result);
		});
	});

	$('passkey-second-button').addEventListener('click', (event) => busy(event.currentTarget, async () => {
		const options = await call('/guard/api/login/passkey/options');
		if (!options.ok) return afterSecondStep(options);
		let credential;
		try { credential = await usePasskey(options.data); } catch (error) { return reportClientError('login', error); }
		afterSecondStep(await call('/guard/api/login/passkey', { credential }));
	}));

	$('passwordless-button').addEventListener('click', (event) => busy(event.currentTarget, async () => {
		const options = await call('/guard/api/passwordless/options');
		if (!options.ok) { notice(messageOf(options)); return; }
		let credential;
		try { credential = await usePasskey(options.data); } catch (error) { return reportClientError('passwordless', error); }
		const result = await call('/guard/api/passwordless', { credential });
		if (result.ok) return loggedIn();
		notice(messageOf(result));
	}));

	$('restart-button').addEventListener('click', () => toPassword(''));

	// First setup with the host's one-time code.
	const setupBody = () => ({ password: $('setup-password').value, setupCode: $('setup-code').value });
	$('setup-form').addEventListener('submit', (event) => {
		event.preventDefault();
		busy(event.submitter, async () => {
			const result = await call('/guard/api/setup/check', setupBody());
			if (!result.ok) { notice(messageOf(result)); return; }
			notice('');
			show($('setup-form'), false); show($('setup-choose'));
			show($('setup-passkey-button'), result.data.passkeyAvailable && webauthnReady());
		});
	});
	$('setup-totp-button').addEventListener('click', (event) => busy(event.currentTarget, async () => {
		const result = await call('/guard/api/setup/totp/start', setupBody());
		if (!result.ok) { notice(messageOf(result)); return; }
		$('setup-qr').src = result.data.qr;
		$('setup-secret').textContent = result.data.secret;
		show($('setup-choose'), false); show($('setup-totp-form'));
		$('setup-totp').focus();
	}));
	$('setup-totp-form').addEventListener('submit', (event) => {
		event.preventDefault();
		busy(event.submitter, async () => {
			const result = await call('/guard/api/setup/totp/confirm', { ...setupBody(), code: $('setup-totp').value });
			if (!result.ok) { notice(messageOf(result)); return; }
			setupDone();
		});
	});
	$('setup-passkey-button').addEventListener('click', (event) => busy(event.currentTarget, async () => {
		const options = await call('/guard/api/setup/passkey/options', setupBody());
		if (!options.ok) { notice(messageOf(options)); return; }
		let credential;
		try { credential = await createPasskey(options.data); } catch (error) { return reportClientError('setup', error); }
		const result = await call('/guard/api/setup/passkey', { ...setupBody(), credential });
		if (!result.ok) { notice(messageOf(result)); return; }
		setupDone();
	}));
	const setupDone = () => {
		show($('setup'), false);
		show($('login-card'));
		state.data.setupOpen = false;
		toPassword('');
		notice('設定完成，請登入。', 'ok');
	};
}

// --- settings page ---------------------------------------------------------------------------------
const TIME = new Intl.DateTimeFormat('zh-TW', { timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
const when = (seconds) => (seconds ? TIME.format(new Date(seconds * 1000)) : '—');

function deviceName(agent) {
	const ua = agent || '';
	const browser = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox'
		: /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : '瀏覽器';
	const system = /iPhone/.test(ua) ? 'iPhone' : /iPad/.test(ua) ? 'iPad' : /Android/.test(ua) ? 'Android'
		: /Windows/.test(ua) ? 'Windows' : /Mac OS X/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '';
	return system ? `${browser} · ${system}` : browser;
}

function el(tag, attrs = {}, ...children) {
	const node = document.createElement(tag);
	for (const [name, value] of Object.entries(attrs)) {
		if (name === 'class') node.className = value;
		else node.setAttribute(name, value);
	}
	for (const child of children) node.append(child);
	return node;
}

async function settingsPage() {
	const goLogin = () => location.replace('/guard/login?next=/guard/settings');
	let me;

	const load = async () => {
		const result = await call('/guard/api/me', null, 'GET');
		if (result.status === 401) return goLogin();
		if (!result.ok) { notice(messageOf(result)); return; }
		me = result.data;
		render();
	};

	const render = () => {
		const devices = $('devices');
		const ordered = [...me.devices].sort((a, b) => Number(b.current) - Number(a.current));
		devices.replaceChildren(...ordered.map((d) => {
			const name = el('div', { class: 'name' }, deviceName(d.userAgent));
			if (d.current) name.append(el('span', { class: 'badge ok' }, '✓ 這台'));
			const via = d.secondStep === 'passkey' ? '🔑 passkey' : '📱 驗證碼';
			const meta = el('div', { class: 'meta' },
				el('span', { title: '登入時間' }, `登入 ${when(d.createdAt)}`),
				el('span', { title: '最後使用' }, `最後 ${when(d.lastUsedAt)}`),
				el('span', { title: '第二步' }, via),
				el('span', { title: '登入時的 IP' }, d.ip));
			const button = el('button', { type: 'button', class: 'danger-outline' }, d.current ? '登出' : '撤銷');
			button.addEventListener('click', () => (d.current ? logout(button) : revoke(d, button)));
			return el('li', { class: 'item', 'data-device': d.id }, name, meta, button);
		}));

		const keys = $('passkeys');
		keys.replaceChildren(...me.passkeys.map((p) => {
			const button = el('button', { type: 'button', class: 'danger-outline' }, '刪除');
			button.addEventListener('click', () => removePasskey(p, button));
			return el('li', { class: 'item', 'data-passkey': p.id },
				el('div', { class: 'name' }, `🔑 ${deviceName(p.userAgent)}`),
				el('div', { class: 'meta' }, el('span', {}, `新增 ${when(p.createdAt)}`), el('span', {}, `最後 ${when(p.lastUsedAt)}`)),
				button);
		}));
		if (!me.passkeys.length) keys.replaceChildren(el('li', { class: 'muted' }, '還沒有 passkey'));
		const canAdd = me.passkeyAvailable && webauthnReady();
		show($('add-passkey-button'), canAdd);
		$('passkey-unavailable').textContent = canAdd ? '' : MESSAGES.passkey_unavailable;
		show($('passkey-unavailable'), !canAdd);

		$('totp-state').textContent = me.totp ? '✓ 已設定' : '未設定';
		$('totp-state').className = me.totp ? 'badge ok' : 'badge off';
		$('totp-replace-button').textContent = me.totp ? '更換' : '設定';
		show($('totp-current'), me.totp); show($('totp-current-label'), me.totp);
	};

	const logout = (button) => busy(button, async () => {
		await call('/guard/api/logout');
		location.replace('/guard/login?out=1');
	});

	const revoke = (device, button) => {
		if (!confirm(`撤銷「${deviceName(device.userAgent)}」？那台裝置要重新登入。`)) return;
		busy(button, async () => {
			const result = await call(`/guard/api/devices/${encodeURIComponent(device.id)}/revoke`);
			if (result.status === 401) return goLogin();
			if (!result.ok) { notice(messageOf(result)); return; }
			notice('已撤銷。', 'ok');
			await load();
		});
	};

	const removePasskey = (passkey, button) => {
		if (!confirm('刪除這把 passkey？刪除後它不能再登入。')) return;
		busy(button, async () => {
			const result = await call(`/guard/api/passkeys/${encodeURIComponent(passkey.id)}/delete`);
			if (result.status === 401) return goLogin();
			if (!result.ok) { notice(messageOf(result)); return; }
			notice('已刪除。', 'ok');
			await load();
		});
	};

	$('logout-button').addEventListener('click', (event) => logout(event.currentTarget));

	$('add-passkey-button').addEventListener('click', (event) => busy(event.currentTarget, async () => {
		const options = await call('/guard/api/passkeys/options');
		if (options.status === 401) return goLogin();
		if (!options.ok) { notice(messageOf(options)); return; }
		let credential;
		try { credential = await createPasskey(options.data.options); } catch (error) { return reportClientError('enroll', error); }
		const result = await call('/guard/api/passkeys', { enrollToken: options.data.enrollToken, credential });
		if (result.status === 401) return goLogin();
		if (!result.ok) { notice(messageOf(result)); return; }
		notice('已新增 passkey。', 'ok');
		await load();
	}));

	const closeTotp = () => {
		show($('totp-start-form'), false); show($('totp-confirm-form'), false); show($('totp-replace-button'));
		$('totp-password').value = ''; $('totp-current').value = ''; $('totp-new').value = '';
	};
	for (const cancel of document.querySelectorAll('.cancel')) cancel.addEventListener('click', closeTotp);
	$('totp-replace-button').addEventListener('click', () => {
		show($('totp-replace-button'), false); show($('totp-start-form'));
		$('totp-password').focus();
	});
	$('totp-start-form').addEventListener('submit', (event) => {
		event.preventDefault();
		busy(event.submitter, async () => {
			const result = await call('/guard/api/totp/start', { password: $('totp-password').value, code: $('totp-current').value });
			if (result.status === 401) return goLogin();
			if (!result.ok) { notice(messageOf(result)); return; }
			notice('');
			$('totp-qr').src = result.data.qr;
			$('totp-secret').textContent = result.data.secret;
			show($('totp-start-form'), false); show($('totp-confirm-form'));
			$('totp-new').focus();
		});
	});
	$('totp-confirm-form').addEventListener('submit', (event) => {
		event.preventDefault();
		busy(event.submitter, async () => {
			const result = await call('/guard/api/totp/confirm', { code: $('totp-new').value });
			if (result.status === 401) return goLogin();
			if (!result.ok) { notice(messageOf(result)); return; }
			closeTotp();
			const others = result.data.otherDevicesEnded;
			notice(others ? `已更換，其他 ${others} 台裝置要重新登入。` : '已更換。', 'ok');
			await load();
		});
	});

	await load();
}

document.addEventListener('DOMContentLoaded', () => {
	if (document.body.dataset.page === 'login') loginPage();
	else if (document.body.dataset.page === 'settings') settingsPage();
});
