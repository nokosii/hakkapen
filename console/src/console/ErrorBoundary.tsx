import { Component, type ReactNode } from 'react';

/**
 * Contains render failures inside the console. Nothing is logged or reported:
 * a failure may carry stored conversation text in its message or stack.
 */
export class ErrorBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
	state = { failed: false };

	static getDerivedStateFromError() {
		return { failed: true };
	}

	render() {
		return this.state.failed ? this.props.fallback : this.props.children;
	}
}
