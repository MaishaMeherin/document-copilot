import { type CSSProperties, useMemo, useState } from 'react'
import { Outlet } from 'react-router-dom'

import { ChatSidebar } from '@/components/chat/chat-sidebar'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import type { ChatContext } from '@/lib/chat'
import { SIDEBAR_LIMITS, SIDEBAR_SHARE, usePanelWidth } from '@/lib/use-panel-width'
import { useThreads } from '@/lib/use-threads'

export function ChatLayout({ email }: { email: string | undefined }) {
  const conversations = useThreads()
  const [chats] = useState<ChatContext['chats']>(() => new Map())
  const panel = usePanelWidth('conversations', SIDEBAR_LIMITS, () => 256)
  const { reload } = conversations
  // Kept, so that dragging the sidebar does not render the whole conversation at each step.
  const context = useMemo<ChatContext>(() => ({ chats, reloadThreads: reload }), [chats, reload])

  return (
    <SidebarProvider
      style={
        { '--sidebar-width': `min(${panel.width}px, ${SIDEBAR_SHARE * 100}vw)` } as CSSProperties
      }
      // The sidebar slides when it is hidden, but it must follow the mouse without a delay.
      className="has-[[role=separator]:active]:[&_[data-slot^=sidebar-]]:transition-none"
    >
      <ChatSidebar email={email} conversations={conversations} panel={panel} />
      <SidebarInset className="min-w-0">
        <header className="sticky top-0 z-10 bg-background p-2">
          <SidebarTrigger />
        </header>
        <Outlet context={context} />
      </SidebarInset>
    </SidebarProvider>
  )
}
