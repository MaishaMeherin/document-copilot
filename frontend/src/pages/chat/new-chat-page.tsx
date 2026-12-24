import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { Examples } from '@/components/chat/examples'
import { MessageInput } from '@/components/chat/message-input'
import { api } from '@/lib/api'
import { openChat, useChatContext } from '@/lib/chat'

export function NewChatPage() {
  const context = useChatContext()
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)

  async function handleSend(text: string) {
    const thread = await api.createThread()
    void openChat(context, thread.id, []).sendMessage({ text })
    void context.reloadThreads()
    void navigate(`/chat/${thread.id}`)
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-6 px-4 pb-24">
      <h1 className="text-2xl font-semibold">What do you want to know?</h1>
      <MessageInput text={text} onTextChange={setText} onSend={handleSend} inputRef={input} />
      <Examples
        onChoose={(question) => {
          setText(question)
          input.current?.focus()
        }}
      />
    </div>
  )
}
