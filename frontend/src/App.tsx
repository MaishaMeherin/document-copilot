import { Navigate, Outlet, Route, Routes } from 'react-router-dom'

import { useUser } from '@/lib/use-user'
import { HomePage } from '@/pages/home'
import { SignInPage } from '@/pages/sign-in'

function App() {
  const user = useUser()

  // Render nothing until the session is known, so signed-in users never see the sign-in page flash.
  if (user === undefined) return null

  return (
    <Routes>
      <Route path="/sign-in" element={user ? <Navigate to="/" replace /> : <SignInPage />} />
      <Route element={user ? <Outlet /> : <Navigate to="/sign-in" replace />}>
        <Route index element={<HomePage email={user?.email} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default App
