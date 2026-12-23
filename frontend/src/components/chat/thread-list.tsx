import { NavLink, useParams } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSkeleton,
} from '@/components/ui/sidebar'
import type { useThreads } from '@/lib/use-threads'

type ThreadListProps = ReturnType<typeof useThreads> & { onSelect: () => void }

export function ThreadList({ threads, error, reload, onSelect }: ThreadListProps) {
  const { threadId } = useParams()

  if (error) {
    return (
      <div role="alert" className="grid justify-items-start gap-2 p-2 text-sm">
        <p>{error}</p>
        <Button variant="outline" size="sm" onClick={reload}>
          Try again
        </Button>
      </div>
    )
  }

  if (!threads) {
    return (
      <div role="status" aria-label="Loading conversations">
        <SidebarMenuSkeleton />
        <SidebarMenuSkeleton />
        <SidebarMenuSkeleton />
      </div>
    )
  }

  if (threads.length === 0) {
    return <p className="p-2 text-sm text-muted-foreground">Your conversations will appear here.</p>
  }

  return (
    <SidebarMenu>
      {threads.map((thread) => {
        const title = thread.title ?? 'Untitled conversation'
        return (
          <SidebarMenuItem key={thread.id}>
            <SidebarMenuButton asChild isActive={thread.id === threadId}>
              <NavLink to={`/chat/${thread.id}`} title={title} onClick={onSelect}>
                <span>{title}</span>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        )
      })}
    </SidebarMenu>
  )
}
