import { SquarePen } from 'lucide-react'
import { Link } from 'react-router-dom'

import { ThreadList } from '@/components/chat/thread-list'
import { SignOutButton } from '@/components/sign-out-button'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenuButton,
  useSidebar,
} from '@/components/ui/sidebar'
import type { useThreads } from '@/lib/use-threads'

interface ChatSidebarProps {
  email: string | undefined
  conversations: ReturnType<typeof useThreads>
}

export function ChatSidebar({ email, conversations }: ChatSidebarProps) {
  const { setOpenMobile } = useSidebar()
  // On phones the sidebar covers the page, so get it out of the way after a choice.
  const close = () => setOpenMobile(false)

  return (
    <Sidebar>
      <SidebarHeader>
        <p className="px-2 py-1 font-semibold">Document Copilot</p>
        <SidebarMenuButton asChild variant="outline">
          <Link to="/" onClick={close}>
            <SquarePen aria-hidden />
            <span>New chat</span>
          </Link>
        </SidebarMenuButton>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Conversations</SidebarGroupLabel>
          <nav aria-label="Conversations">
            <ThreadList {...conversations} onSelect={close} />
          </nav>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="border-t">
        <p className="truncate px-2 text-sm text-muted-foreground" title={email}>
          {email}
        </p>
        <SignOutButton />
      </SidebarFooter>
    </Sidebar>
  )
}
