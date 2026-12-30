<!-- Sent by the dispatcher to {{key}}-mgr after it was reopened with its old conversation.
     Values: id, slug, job. -->
{{skill}} manage {{id}} {{job}} reopened
{{language_line}}
The team was closed and your conversation was reopened in the tab "{{tab}}". Every tab, pane and
watcher id from before is invalid; the files, branches and tickets may have changed since.
Follow "Reopened" in references/manager.md: reopen your recorded dev / review agents, start your
watcher, and report where the ticket stands. Do not start new work and do not repeat a prompt you
sent before; wait for the user's go-ahead.
Every question to the user states the problem, the decision and what each option leads to
(references/questions.md). Assume the user does not remember this ticket.
End every reply with one line `STATUS: <one sentence>`.
