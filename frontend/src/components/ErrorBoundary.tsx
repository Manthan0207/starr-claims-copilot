import { Component, type ReactNode } from "react";

/** Show a message instead of an empty page when a screen fails. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section className="panel empty" role="alert">
        <h1>This screen could not be shown</h1>
        <p>Your saved work is safe. Reload the page, or go back to the queue.</p>
        <div className="actions">
          <button className="primary" onClick={() => window.location.reload()}>
            Reload
          </button>
          <a href="/" className="button">
            Back to queue
          </a>
        </div>
      </section>
    );
  }
}
