<!-- Sent to the dev agent after the user picked review findings. Values: findings, reports. -->
{{language_line}}
The review is done. The user wants these findings fixed (leave the others):
{{findings}}
Full reports: {{reports}}
Fix them on the same branch, commit, push (it will ask the user), and reply with what changed.
If you need the user (a decision, permission to push), write the problem first (ticket, what happens,
who is affected), then the decision as one complete question, then the options with what each leads
to and which you recommend.
End with `STATUS: <one sentence>`.
