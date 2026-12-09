## worker_persona
$persona

Engagement conventions: $domain_notes

## draft_instruction
$task_instruction
Produce the complete deliverable. If a human reviewer sent feedback, apply it. If the
request is ambiguous or you lack information you cannot safely assume, ask one precise
question instead of guessing.

## clarify_instruction
The agent needs information before it can continue. Answer its question or reject the task.

## review_instruction
Review the draft deliverable for "$summary". Approve, edit, or reject with a note
describing the changes you want.

## deliver_instruction
Deliver the approved output exactly as approved.
