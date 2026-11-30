# Proposed DOCX measurement screen

Review this rule set and the exact implementation bytes before running it on a pool. The tests use invented files. The screen exposes only a pass or a stable rejection reason, and `screen_docx` takes bytes without rewriting them. The old screen remains a separate recipe. Package and rendering rules are based on Open Packaging Conventions and WordprocessingML. [ECMA-376](https://ecma-international.org/publications-and-standards/standards/ecma-376/) · [WordprocessingML stories](https://learn.microsoft.com/en-us/office/open-xml/word/structure-of-a-wordprocessingml-document)

| Decision | Rule proposed for the new screen |
| --- | --- |
| Package limits | DOCX only. 32 MiB source, 4,096 ZIP entries, 32 MiB per expanded part and 128 MiB expanded total. Check ZIP readability and CRCs, content types, relationship targets, XML well-formedness and a single declared main WordprocessingML document body. |
| Passwords and macros | Hold encrypted ZIP and OLE envelopes, VBA parts, macro-enabled content types and ActiveX. |
| Content dependencies | Hold imported chunks and subdocuments. Hold every external relationship, including unused relationships, unless its full type URI is an approved passive hyperlink or attached-template URI. Hold direct external image references in VML or SVG. Keep cached external links with embedded copies on hold until both exporters demonstrate use of the copy. |
| Fields | Check simple and split complex instructions. Allow the enumerated internal document fields. Hold include, link, mail/DDE, clock, external or unclassified instructions. A stored field result alone does not establish that both exports use it. |
| Passive metadata | Keep typed unknown parts, ordinary hyperlinks, inert addresses and an attached template in a settings part with automatic style updating off. Accept the Microsoft transitional or ECMA strict relationship namespace for those two full URIs. External hyperlink IDs can be used only by WordprocessingML or DrawingML hyperlink elements, and external template IDs only by the WordprocessingML attached-template element. An external template with `linkStyles` enabled can change rendered styles and is held. |

A field cache, linked image cache, or retained passive-template example needs an invented render witness where the distinction depends on producer behavior. The rule bytes and file limits are for eval review. The screen takes no pool path and has no command to run against a pool. The DOCX repeat check is independent of the source-text coverage and scorer acceptance.

The old screen passed 10 of 980 sources. The proposed changes follow that count and precede E selection, export, and reader runs. The new screen count is still unmeasured. The new export chains use Linux and the pinned image fonts, which can change the appearance relative to a publisher's own export.
