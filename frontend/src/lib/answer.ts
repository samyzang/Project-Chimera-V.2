// The body of POST /approvals/{id}/answer (chimera.api.schemas.AnswerRequest).

import type { AnswerRequest } from '../api/types'

export const ANSWER_MAX = 8000
export const ANSWERED_BY_MAX = 120

export interface AnswerInput {
  answer: string
  answeredBy: string
  minutesSpent: number
}

/** Why the answer cannot be sent yet, or null when it can. */
export function answerBlocker(input: Pick<AnswerInput, 'answer' | 'answeredBy'>): string | null {
  const answer = input.answer.trim()
  if (!answer) return 'Write your answer to the question.'
  if (answer.length > ANSWER_MAX) return `Keep the answer under ${ANSWER_MAX} characters.`
  if (input.answeredBy.trim().length > ANSWERED_BY_MAX) {
    return `Keep your name under ${ANSWERED_BY_MAX} characters.`
  }
  return null
}

/** The exact request body: trimmed text, a named answerer, non-negative minutes. */
export function answerRequestBody(input: AnswerInput): AnswerRequest {
  const minutes = Number.isFinite(input.minutesSpent) && input.minutesSpent > 0 ? input.minutesSpent : 0
  return {
    answer: input.answer.trim(),
    answered_by: input.answeredBy.trim() || 'owner',
    minutes_spent: Math.round(minutes * 10) / 10,
  }
}
