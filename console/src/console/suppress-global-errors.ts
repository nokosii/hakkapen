/**
 * Keep console failures out of global error reporting: an uncaught error or
 * rejection may carry stored conversation text. Failures are handled where
 * they occur and shown with fixed wording only.
 */
window.addEventListener('error', (event) => event.preventDefault());
window.addEventListener('unhandledrejection', (event) => event.preventDefault());
