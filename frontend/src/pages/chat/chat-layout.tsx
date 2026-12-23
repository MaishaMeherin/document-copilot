import { useState } from 'react'
import { Outlet } from 'react-router-dom'

import { ChatSidebar } from '@/components/chat/chat-sidebar'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import type { ChatContext } from '@/lib/chat'
import { useThreads } from '@/lib/use-threads'

export function ChatLayout({ email }: { email: string | undefined }) {
  const conversations = useThreads()
  const [chats] = useState<ChatContext['chats']>(() => new Map())
  const context: ChatContext = { chats, reloadThreads: conversations.reload }

  return (
    <SidebarProvider>
      <ChatSidebar email={email} conversations={conversations} />
      <SidebarInset>
        <header className="sticky top-0 z-10 bg-background p-2">
          <SidebarTrigger />
        </header>
        <Outlet context={context} />
      </SidebarInset>
    </SidebarProvider>
  )
}
