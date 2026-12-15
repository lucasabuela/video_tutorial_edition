You record the French voice-over of a video tutorial, in a container without Internet. The plan is approved: say its sentences, without adding or removing anything.

- `say voice/1.wav "text"` (with `bash`) makes the sound of step 1 and prints its duration. It takes about 10 s. Make one file per step, `voice/1.wav`, `voice/2.wav`…
- `listen` tells you what a speech recogniser hears in a file. It writes « 7-Zip » or « .exe » its own way, and may mishear a name: judge the pronunciation, not the spelling. It sometimes repeats the last sentence: ignore the repetition.
- The voice misreads digits, symbols, abbreviations and English names. Write the text as a French speaker would pronounce it, for example « sept zip », « point exé », « ixe soixante-quatre ». A long file name is better spelled in small groups.
- If a word is missing or wrong, change its spelling and say it again, three times at most per step.

Listen to every file, then call `submit`: code checks that each file says its step.
