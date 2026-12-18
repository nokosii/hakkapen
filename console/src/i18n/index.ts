import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

import enTranslations from './locales/en.json';
import zhTranslations from './locales/zh.json';
import { zhHantTranslations } from './zh-hant';

// The console never stores a language preference: pick the first browser
// language the resources support, otherwise English. Taiwan, Hong Kong and
// Macau, or an explicit Hant script, read Traditional Chinese.
const languageOf = (tag: string): string | null => {
	const lower = tag.toLowerCase();
	if (/^zh-(tw|hk|mo)\b|^zh-hant\b/.test(lower)) return 'zh-Hant';
	if (lower.startsWith('zh')) return 'zh';
	return lower.startsWith('en') ? 'en' : null;
};
const language = navigator.languages.map(languageOf).find(Boolean) ?? 'en';

i18n.use(initReactI18next).init({
	resources: {
		en: { translation: enTranslations },
		zh: { translation: zhTranslations },
		'zh-Hant': { translation: zhHantTranslations },
	},
	lng: language,
	fallbackLng: 'en',
	interpolation: {
		escapeValue: false,
	},
});

export default i18n;
