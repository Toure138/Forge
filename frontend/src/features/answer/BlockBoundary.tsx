import { Component, type ReactNode } from 'react'

interface Props {
  /** The text of the block: another one is tried again. */
  source: string
  /** Shown if the block cannot be. */
  fallback: ReactNode
  children: ReactNode
}

/** A block whose display fails shows its text, and disturbs nothing else (FR-5). */
export class BlockBoundary extends Component<Props, { failed: boolean; source: string }> {
  override state = { failed: false, source: this.props.source }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  static getDerivedStateFromProps({ source }: Props, state: { source: string }) {
    return source === state.source ? null : { failed: false, source }
  }

  override render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}
