import { SquarePen } from 'lucide-react'
import { Link } from 'react-router-dom'

import { ResizeHandle } from '@/components/chat/resize-handle'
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
import { SIDEBAR_LIMITS, SIDEBAR_SHARE, type usePanelWidth } from '@/lib/use-panel-width'
import type { useThreads } from '@/lib/use-threads'

interface ChatSidebarProps {
  email: string | undefined
  conversations: ReturnType<typeof useThreads>
  panel: ReturnType<typeof usePanelWidth>
}

export function ChatSidebar({ email, conversations, panel }: ChatSidebarProps) {
  const { open, isMobile, setOpenMobile } = useSidebar()
  // On phones the sidebar covers the page, so get it out of the way after a choice.
  const close = () => setOpenMobile(false)

  return (
    // Above the page's top bar, which would cover half of the edge.
    <Sidebar className="z-20">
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
      {open && !isMobile && (
        <ResizeHandle
          label="Width of the conversations"
          edge="right"
          panel={panel}
          limits={SIDEBAR_LIMITS}
          getRoom={() => window.innerWidth * SIDEBAR_SHARE}
        />
      )}
    </Sidebar>
  )
}
