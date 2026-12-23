import { Navigate, Route, Routes } from 'react-router-dom'

import { useUser } from '@/lib/use-user'
import { ChatLayout } from '@/pages/chat/chat-layout'
import { ConversationPage } from '@/pages/chat/conversation-page'
import { NewChatPage } from '@/pages/chat/new-chat-page'
import { SignInPage } from '@/pages/sign-in'

function App() {
  const user = useUser()

  // Render nothing until the session is known, so signed-in users never see the sign-in page flash.
  if (user === undefined) return null

  if (user === null) {
    return (
      <Routes>
        <Route path="/sign-in" element={<SignInPage />} />
        <Route path="*" element={<Navigate to="/sign-in" replace />} />
      </Routes>
    )
  }

  return (
    <Routes>
      {/* The key drops one user's conversations if another signs in from a different tab. */}
      <Route element={<ChatLayout key={user.id} email={user.email} />}>
        <Route index element={<NewChatPage />} />
        <Route path="/chat/:threadId" element={<ConversationPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default App
