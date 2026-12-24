# 18. Saving web articles

## The idea

A book on your shelf says the same thing in twenty years. A web page does not: it is
edited, moved, put behind a paywall, or deleted. A citation to "the article at this
address" is only a hope that the page still says it. So the library treats a web page
like any other source: it keeps the **bytes as they were** on the day you saved them, and
reads the text from that copy. The saved copy is the evidence.

```powershell
uv run lib save https://example.com/some-article     # fetch and keep today's copy
uv run lib add "Some Article.html"                   # or a page you saved yourself
```

## Saving again

Save the same address next month and one of two things happens:

* The page has not changed: the bytes hash the same, so nothing is added (`reused`).
* The page has changed: the new copy becomes a **new edition of the same work**, labelled
  `saved 2027-01-24`. Search uses the newest; a citation to the old copy still opens the
  words it quoted, because that copy never changes.

This is the same rule as a second edition of a book (note 04), applied to the web.

## Finding the article in the page

Most of a web page is not the article. A typical news page is menus, a cookie banner,
share buttons, "related stories", comments and a footer around a few paragraphs of text.
`parsers/web.py` keeps the article in three steps:

1. **Where is the content?** Pages built well mark it with `<article>` or `<main>`. If
   there is one, only that is read; otherwise the whole `<body>`. An `<article>` with
   almost nothing in it (a teaser) falls back to the body.
2. **What is never content?** `nav`, `header`, `footer`, `aside`, forms, buttons, scripts
   and styles are skipped, as is anything whose `class` or `id` says `cookie`, `share`,
   `comments`, `newsletter`, `related`, `advert` and similar.
3. **What is left** is split into paragraphs at block elements and grouped into sections
   under the page's own headings, like an e-book's chapters.

The title, author, date and the page's own address come from its metadata
(`og:title`, `author`, `article:published_time`, `<link rel="canonical">`). The date goes
into the catalogue as said by the file, so results show how old the article is.

## What it cannot do

* **Pages that build their text with JavaScript**, and pages behind a login, arrive
  nearly empty. The import says so. Save those from the browser instead (File > Save
  Page As, or the free SingleFile extension) and `lib add` the file.
* **Images are not saved**, only the HTML. The text is what is searched and cited.
* The rules above are heuristics. A page with unusual markup may keep a menu or lose a
  sidebar note. Because the original bytes are kept, a better reader later re-reads the
  same copy and makes a new rendition; nothing is lost.

## Being polite

`lib save` fetches one page when you ask for it, with a plain client name and no
personal details, follows redirects, and refuses anything that is not a web page or is
larger than 20 MB. It is a bookmark that keeps the page, not a crawler.

## Check yourself

1. Why store the page's bytes instead of only the extracted text?
2. You saved an article in March and quoted it. In June the author rewrites the
   paragraph and you save it again. What does your March citation show?
3. A page imports with "almost no article text". What is the likely cause, and the fix?

<details><summary>Answers</summary>

1. The bytes are the evidence of what the page said. Extraction rules will improve; with
   the original kept, a better reader can re-read the same copy. Text alone could never
   be re-checked.
2. Exactly what you quoted. The June copy is a new edition; the March edition and its
   citation are unchanged and still open.
3. The page builds its text with JavaScript, or it is behind a login or paywall. Save it
   from your browser, where the text has already been built, and `lib add` the file.
</details>
