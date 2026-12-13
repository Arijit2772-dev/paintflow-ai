import api from './client'

// AI answers can take several tool calls, so allow longer than the global 10 s timeout.
export const sendChat = (message, history = []) =>
  api.post('/copilot/chat', { message, history }, { timeout: 90000 })

export const fetchCopilotStatus = () => api.get('/copilot/status')
