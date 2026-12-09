// The submit-confirmation guard.
//
// Chimera never submits an application. POST /applications/{id}/submitted only
// records that the user submitted it themselves on the employer's site, and the
// database refuses SUBMITTED without that confirmation. The dashboard adds its
// own guard so the request is never sent unless the user explicitly ticked the
// confirmation for this exact application.

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export interface SubmissionConfirmation {
  applicationId: string
  /** True only when the user ticked "I submitted this application myself". */
  userConfirmed: boolean
}

export function isUuid(value: string): boolean {
  return UUID_RE.test(value.trim())
}

/** Why the submission cannot be recorded yet, or null when it can. */
export function submissionBlocker(input: SubmissionConfirmation): string | null {
  if (!isUuid(input.applicationId)) return 'Enter the application id (a UUID).'
  if (input.userConfirmed !== true) {
    return 'Confirm that you submitted this application yourself on the employer’s site.'
  }
  return null
}

export class SubmissionNotConfirmedError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'SubmissionNotConfirmedError'
  }
}
