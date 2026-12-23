# Simple source labels and confirmed Hakka reading

The user's latest instruction replaces the source-card presentation in ADR-0027: hide source cards and show only the accepted answer's source category (RAG knowledge, translation or web). Source records, versions, original excerpts, candidate selection and governance stay available internally. An attempted or failed RAG query is not displayed as the source of a web answer. Word annotations retain meanings and readings with the simple category instead of document details.

Trusted `hak` reply units and machine-translation candidates receive reading controls with both Sixian and Hailu, including complete translated passages. Mandarin and mixed-language explanations do not receive a whole-text Hakka reading option. Persist the accepted source and unit-derived content language in history. Old translation candidates can establish language only when their entire word/text matches the displayed answer; Han characters and the user's request do not establish language.

The AI draft endpoint produces full Hakka through the existing validated translation path and labels that output accordingly. Its unedited prose, stories and poetry can be read immediately. Handwritten, polished or edited text needs the author's explicit confirmation that the whole text is Hakka; confirmation is bound to the exact text. Changing the text invalidates cached audio and language confirmation. Removing confirmation stops playback. Do not silently classify arbitrary Mandarin text as Hakka.

Keep the existing per-dialect audio cache, long-passage segmentation, stop and completed-file download behavior. Speech recognition and voice calls remain disabled.
