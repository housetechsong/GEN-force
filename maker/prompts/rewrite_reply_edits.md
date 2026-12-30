Reply format for this step only: first the differences you found, most damaging first (at most 12 short bullets, no
code), then edits to the current module, not a new module, as one or more blocks:
<<<<<<< SEARCH
(lines copied exactly from the current module)
=======
(the lines that replace them)
>>>>>>> REPLACE
Copy the SEARCH lines character for character, with their indentation, and take enough of them that they occur only
once in the module. Blocks are applied one after another. An empty replacement deletes the lines. To add code, put the
line just before it in SEARCH and repeat that line at the top of the replacement. If most of the module has to change
(for example the whole pose or the overall proportions), return the complete module in exactly one ```javascript fenced
code block instead of blocks.
