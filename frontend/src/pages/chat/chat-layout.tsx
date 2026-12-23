import { Outlet } from 'react-router-dom'

import { ChatSidebar } from '@/components/chat/chat-sidebar'
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar'
import { useThreads } from '@/lib/use-threads'

export function ChatLayout({ email }: { email: string | undefined }) {
  const conversations = useThreads()

  return (
    <SidebarProvider>
      <ChatSidebar email={email} conversations={conversations} />
      <SidebarInset>
        <header className="p-2">
          <SidebarTrigger />
        </header>
        <Outlet />
      </SidebarInset>
    </SidebarProvider>
  )
}
