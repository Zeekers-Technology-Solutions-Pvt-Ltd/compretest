// In-depth, page-scoped tour for the AI Question Generator — Chat page
// (AdminAiChat.jsx). Each `id` must exactly match a data-tutorial-id="..."
// attribute on the corresponding element in that file. See
// usePageTutorial in TutorialContext.jsx for how this auto-starts / gets
// replayed.
//
// All three panels always render (each shows its own placeholder text
// when empty), so nothing here needs `skipIfMissing`.
export const aiChatTutorialSteps = [
  {
    id: 'ai-chat-conversations',
    title: 'Conversations',
    body: 'Every chat is saved here so you can pick up where you left off — start a new one anytime with "+ New chat".',
    placement: 'right',
  },
  {
    id: 'ai-chat-panel',
    title: 'Chat Naturally',
    body: 'Ask for questions in plain English — "Generate 10 medium Python questions about decorators" — then keep refining with follow-ups like "make question 3 harder" or "delete question 7".',
    placement: 'right',
  },
  {
    id: 'ai-chat-questions',
    title: 'Live Question Review',
    body: 'Generated questions appear here as they\u2019re created. Edit, regenerate, or delete any one individually, then Save All to send the approved ones to the Question Bank.',
    placement: 'left',
  },
]
