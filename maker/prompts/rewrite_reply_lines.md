Reply format for this step only: first the differences you found, most damaging first (at most 12 short bullets, no
code), then edits to the current module, not a new module, as one or more blocks:
<<<<<<< LINES 120-134
(how line 120 starts, at most 30 characters)
(how line 134 starts, at most 30 characters)
=======
(the lines that replace lines 120 to 134)
>>>>>>> REPLACE
Every line of the current module below starts with its number and a bar. The numbers are not part of the code: leave them
out of the replacement lines. Both numbers are included in the range, and they always mean the module as printed here,
whatever the other blocks do. For a single line write LINES 120 and one quoted start. Ranges must not overlap. Do not
copy the old lines beyond the quoted starts. An empty replacement deletes the lines. To add code after line 120, replace
line 120 with itself followed by the new lines. Keep the ranges tight: one block for each place that changes.
If most of the module has to change
(for example the whole pose or the overall proportions), return the complete module in exactly one ```javascript fenced
code block instead of blocks.
