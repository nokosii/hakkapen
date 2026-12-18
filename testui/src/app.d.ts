declare global {
	namespace App {
		interface Locals {
			/** This browser's test login: the guard's device ID behind the test-site login (#19), else a cookie. */
			loginId: string;
		}
	}
}

export {};
