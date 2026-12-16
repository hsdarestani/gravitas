/* ==========================================================================
   GRAVIQUEST WORKSPACE ICONS
   Sixty-six marks for the product interface and the home page's method strip, drawn to the same geometry as the
   sixteen in the brand book (section 11) so the workspace and the public site
   speak with one hand.

   These replace two foreign vocabularies that had grown into the workspace:
   a vendored subset of Lucide, and a scattering of Unicode geometric glyphs
   (U+25C7 as "Overview", U+2191 as "Files", U+2659 — a chess pawn — as
   "Team"). Both were disagreeing with the brand set and with each other, and
   the glyphs additionally rendered at whatever weight and baseline the user's
   font stack happened to supply.

   Every mark here was fitted by the book's own procedure rather than eyeballed:
   rasterised, its ink centroid solved onto (12, 12), scaled until the ink
   extent reaches the common optical cap of 19.6 units, and given a
   counter-scaled stroke-width so it still draws at 1.7 whatever its transform.
   That is why no two scale or stroke-width attributes below match. The accent
   dot, where a mark carries one, is re-cut to 3.1 units across in the final
   frame, as the book requires — except where the solid shape is structural
   (a figure's head, a node in a graph), which keeps the size it was drawn at.

   Marks for THINGS carry the accent dot. Marks for ACTIONS (plus, arrow,
   close, check, search…) do not, which is the same split the brand book makes
   between the product set and the interface set.

   Sizes: 1.25rem or smaller in the interface, as the book specifies. Never on
   a plate — the plate is reserved for the six public section marks.
   ==========================================================================*/
(function () {
  'use strict';

  var marks = {
    home: "<g transform=\"translate(0.241 -1.483) scale(0.980000)\" stroke-width=\"1.735\"><path d=\"M3 10.2 12 3l9 7.2\"/><path d=\"M5.2 12v8.2a1 1 0 0 0 1 1h11.6a1 1 0 0 0 1-1V12\"/><circle cx=\"12\" cy=\"16.4\" r=\"1.582\" fill=\"currentColor\" stroke=\"none\"/></g>",
    overview: "<g transform=\"translate(0.647 0.325) scale(0.946052)\" stroke-width=\"1.797\"><rect x=\"2.6\" y=\"3.4\" width=\"18.8\" height=\"17.2\" rx=\"4\"/><path d=\"M2.6 9.4h18.8\"/><path d=\"M13.4 14.2h5\"/><path d=\"M13.4 17.4h3\"/><circle cx=\"7.6\" cy=\"15.8\" r=\"1.638\" fill=\"currentColor\" stroke=\"none\"/></g>",
    projects: "<g transform=\"translate(0.758 -0.858) scale(0.968270)\" stroke-width=\"1.756\"><path d=\"M2.8 6.4a2 2 0 0 1 2-2h4.3a2 2 0 0 1 1.6.8l1 1.4a2 2 0 0 0 1.6.8h5.9a2 2 0 0 1 2 2v9.2a2 2 0 0 1-2 2H4.8a2 2 0 0 1-2-2z\"/><circle cx=\"12\" cy=\"14.4\" r=\"1.601\" fill=\"currentColor\" stroke=\"none\"/></g>",
    notes: "<g transform=\"translate(1.586 0.550) scale(0.889943)\" stroke-width=\"1.910\"><path d=\"M5.6 3.6a1.6 1.6 0 0 1 1.6-1.6h6.2l5 5v13.4a1.6 1.6 0 0 1-1.6 1.6H7.2a1.6 1.6 0 0 1-1.6-1.6z\"/><path d=\"M13.4 2v5h5\"/><path d=\"M9.2 11.2h5.6\"/><path d=\"M9.2 14.4h3.4\"/><circle cx=\"10\" cy=\"18\" r=\"1.742\" fill=\"currentColor\" stroke=\"none\"/></g>",
    files: "<g transform=\"translate(0.650 1.082) scale(0.945894)\" stroke-width=\"1.797\"><rect x=\"2.6\" y=\"4.4\" width=\"18.8\" height=\"15.2\" rx=\"3.2\"/><path d=\"M2.6 11.2h18.8\"/><path d=\"M9.4 4.4V2.6h5.2v1.8\"/><circle cx=\"12\" cy=\"15.4\" r=\"1.639\" fill=\"currentColor\" stroke=\"none\"/></g>",
    datasets: "<g transform=\"translate(0.715 -0.207) scale(0.968270)\" stroke-width=\"1.756\"><rect x=\"2.8\" y=\"3.6\" width=\"18.4\" height=\"16.8\" rx=\"3.2\"/><path d=\"M2.8 9.2h18.4\"/><path d=\"M2.8 14.8h18.4\"/><path d=\"M12 9.2v11.2\"/><circle cx=\"7.4\" cy=\"17.6\" r=\"1.601\" fill=\"currentColor\" stroke=\"none\"/></g>",
    collaboration: "<g transform=\"translate(1.073 1.079) scale(0.906898)\" stroke-width=\"1.875\"><circle cx=\"8.6\" cy=\"12\" r=\"6.4\"/><circle cx=\"15.4\" cy=\"12\" r=\"6.4\"/><circle cx=\"12\" cy=\"12\" r=\"1.709\" fill=\"currentColor\" stroke=\"none\"/></g>",
    team: "<g transform=\"translate(0.645 0.673) scale(0.945894)\" stroke-width=\"1.797\"><path d=\"M2.6 20.4v-1.7a4.6 4.6 0 0 1 4.6-4.6h3.4a4.6 4.6 0 0 1 4.6 4.6v1.7\"/><path d=\"M17 14.4a4.6 4.6 0 0 1 4.4 4.6v1.4\"/><path d=\"M16.2 4.2a3.5 3.5 0 0 1 0 6.8\"/><circle cx=\"8.9\" cy=\"7.4\" r=\"3.5\" fill=\"currentColor\" stroke=\"none\"/></g>",
    tasks: "<g transform=\"translate(0.996 0.562) scale(0.945752)\" stroke-width=\"1.798\"><path d=\"M2.6 6.4 4.4 8.2 8 4.6\"/><path d=\"M11.4 6.4h10\"/><path d=\"M11.4 12h10\"/><path d=\"M11.4 17.6h10\"/><path d=\"M2.6 12h3.6\"/><circle cx=\"4.4\" cy=\"17.6\" r=\"1.639\" fill=\"currentColor\" stroke=\"none\"/></g>",
    content: "<g transform=\"translate(-0.333 0.397) scale(0.949432)\" stroke-width=\"1.791\"><path d=\"M7.4 2.6h8.4a2 2 0 0 1 2 2v11.8a2 2 0 0 1-2 2H7.4a2 2 0 0 1-2-2V4.6a2 2 0 0 1 2-2z\"/><path d=\"M8.8 21.4h8.6a3 3 0 0 0 3-3V7.6\"/><path d=\"M9.2 7.4h4.8\"/><circle cx=\"9.8\" cy=\"11.4\" r=\"1.633\" fill=\"currentColor\" stroke=\"none\"/></g>",
    planning: "<g transform=\"translate(0.794 0.673) scale(0.946052)\" stroke-width=\"1.797\"><path d=\"M2.6 18.4h18.8\"/><path d=\"M6.2 18.4V9.6\"/><path d=\"M12 18.4V4.6\"/><path d=\"M17.8 18.4v-6.2\"/><circle cx=\"6.2\" cy=\"7.4\" r=\"1.5\"/><circle cx=\"17.8\" cy=\"10\" r=\"1.5\"/><circle cx=\"12\" cy=\"2.6\" r=\"1.638\" fill=\"currentColor\" stroke=\"none\"/></g>",
    mindmap: "<g transform=\"translate(1.321 2.143) scale(0.893620)\" stroke-width=\"1.902\"><circle cx=\"4.4\" cy=\"6\" r=\"2.4\"/><circle cx=\"19.6\" cy=\"6\" r=\"2.4\"/><circle cx=\"12\" cy=\"20.4\" r=\"2.4\"/><path d=\"M6.4 7.4 10.6 11.6\"/><path d=\"M17.6 7.4 13.4 11.6\"/><path d=\"M12 14.8v3.2\"/><circle cx=\"12\" cy=\"12.8\" r=\"1.735\" fill=\"currentColor\" stroke=\"none\"/></g>",
    storage: "<g transform=\"translate(0.381 0.574) scale(0.968270)\" stroke-width=\"1.756\"><path d=\"M4.4 4.6a1.8 1.8 0 0 1 1.8-1.8h11.6a1.8 1.8 0 0 1 1.8 1.8v14.8a1.8 1.8 0 0 1-1.8 1.8H6.2a1.8 1.8 0 0 1-1.8-1.8z\"/><path d=\"M4.4 13.6h15.2\"/><circle cx=\"12\" cy=\"8\" r=\"1.601\" fill=\"currentColor\" stroke=\"none\"/></g>",
    activity: "<g transform=\"translate(0.957 -0.750) scale(0.949771)\" stroke-width=\"1.790\"><path d=\"M2.6 14.6h3.8l2.4-7.2 3.4 12 2.8-9.2 1.8 4.4h4.6\"/></g>",
    share: "<g transform=\"translate(-1.224 0.329) scale(0.972384)\" stroke-width=\"1.748\"><circle cx=\"18.4\" cy=\"5.4\" r=\"2.6\"/><circle cx=\"18.4\" cy=\"18.6\" r=\"2.6\"/><path d=\"M7.6 10.8 16 6.6\"/><path d=\"M7.6 13.2 16 17.4\"/><circle cx=\"5.6\" cy=\"12\" r=\"2.6\" fill=\"currentColor\" stroke=\"none\"/></g>",
    secure: "<g transform=\"translate(0.739 -0.407) scale(0.938477)\" stroke-width=\"1.811\"><rect x=\"3.6\" y=\"10.2\" width=\"16.8\" height=\"11.2\" rx=\"3\"/><path d=\"M7.4 10.2V7a4.6 4.6 0 0 1 9.2 0v3.2\"/><circle cx=\"12\" cy=\"15.8\" r=\"1.652\" fill=\"currentColor\" stroke=\"none\"/></g>",
    target: "<g transform=\"translate(0.332 0.331) scale(0.968448)\" stroke-width=\"1.755\"><circle cx=\"12\" cy=\"12\" r=\"9.2\"/><circle cx=\"12\" cy=\"12\" r=\"4.8\"/><circle cx=\"12\" cy=\"12\" r=\"1.600\" fill=\"currentColor\" stroke=\"none\"/></g>",
    cycle: "<g transform=\"translate(-1.028 0.184) scale(1.038200)\" stroke-width=\"1.637\"><path d=\"M20.4 12a8.4 8.4 0 1 1-2.9-6.35\"/><path d=\"M20.8 3.2v5.2h-5.2\"/><circle cx=\"12\" cy=\"12\" r=\"1.493\" fill=\"currentColor\" stroke=\"none\"/></g>",
    meeting: "<g transform=\"translate(0.225 0.531) scale(0.968286)\" stroke-width=\"1.756\"><circle cx=\"12\" cy=\"12\" r=\"9.2\"/><path d=\"M12 6.6V12l3.8 2.4\"/></g>",

    /* ---- One mark per destination --------------------------------------
       Until these were drawn the set had twenty-two marks for things and the
       workspace had around sixty things to mark, so the same drawing was
       made to stand for unrelated places. The bar chart that means Planning
       also stood for Opportunities, the Course catalog, LMS Admin, Learning
       Paths and Upcoming; the briefcase for Files, both Libraries, Sources
       and Saved; the target for Skills, Certificates, Progress, Blocked and
       Favorites. Three names the navigation asked for — mail, lab, link —
       did not exist at all and fell back to Overview without a word. A mark
       that means five things means none of them, so each destination now
       has its own, and two rows in one index never share a drawing.

       Fitted by the same procedure as everything above: ink centroid on
       (12, 12), 19.6 cap, stroke counter-scaled to 1.7, accent dot re-cut to
       3.1 across. The dot marks what the drawing is about — the card in
       motion on the board, the day on the calendar, the item dropping into
       the inbox, the point of the exclamation. Link carries none, for the
       reason Activity carries none: it draws a relation, not an object. The
       head on People is structural, as it is on Team. */
    dashboard: "<g transform=\"translate(0.552 0.414) scale(0.972826)\" stroke-width=\"1.747\"><rect x=\"2.8\" y=\"2.8\" width=\"8\" height=\"10.4\" rx=\"2.2\"/><rect x=\"13.2\" y=\"2.8\" width=\"8\" height=\"6\" rx=\"2.2\"/><rect x=\"13.2\" y=\"11.6\" width=\"8\" height=\"9.6\" rx=\"2.2\"/><rect x=\"2.8\" y=\"15.6\" width=\"8\" height=\"5.6\" rx=\"2.2\"/><circle cx=\"6.8\" cy=\"8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g>",
    // Bell (2026-11-26), for Notifications in the site and Forum headers:
    // drawn to the procedure above; a thing, so it carries the dot, and the
    // dot is the clapper - the notification itself.
    bell: "<g transform=\"translate(0.24 -0.3) scale(0.98)\" stroke-width=\"1.735\"><path d=\"M12 3.4v2\"/><path d=\"M6.2 16V11.2a5.8 5.8 0 0 1 11.6 0V16l1.9 2.2H4.3z\"/><circle cx=\"12\" cy=\"21\" r=\"1.582\" fill=\"currentColor\" stroke=\"none\"/></g>",
    library: "<g transform=\"translate(1.926 1.225) scale(0.844738)\" stroke-width=\"2.012\"><rect x=\"2.4\" y=\"3.2\" width=\"6.8\" height=\"17.6\" rx=\"1.8\"/><rect x=\"11\" y=\"6.4\" width=\"4\" height=\"14.4\" rx=\"1.4\"/><path d=\"M16.40 19.82 20.07 20.80 23.59 7.66 19.92 6.68z\"/><circle cx=\"5.8\" cy=\"8.2\" r=\"1.835\" fill=\"currentColor\" stroke=\"none\"/></g>",
    discussion: "<g transform=\"translate(0.446 0.882) scale(0.952128)\" stroke-width=\"1.785\"><path d=\"M4.6 3.2h9.8a2 2 0 0 1 2 2v6.4a2 2 0 0 1-2 2H9.2l-3.8 3.2v-3.2h-.8a2 2 0 0 1-2-2V5.2a2 2 0 0 1 2-2z\"/><path d=\"M19.4 9.2h-.2M19.4 9.2a2 2 0 0 1 2 2v5.6a2 2 0 0 1-2 2h-.6v3l-3.6-3h-3.4a2 2 0 0 1-2-2v-.6\"/><circle cx=\"9.6\" cy=\"8.4\" r=\"1.628\" fill=\"currentColor\" stroke=\"none\"/></g>",
    progress: "<g transform=\"translate(-0.822 -0.702) scale(1.040700)\" stroke-width=\"1.634\"><path d=\"M5.9 20.5A8.6 8.6 0 1 1 18.1 20.5\"/><path d=\"M12 14.4 16.4 9.6\"/><circle cx=\"12\" cy=\"14.4\" r=\"1.489\" fill=\"currentColor\" stroke=\"none\"/></g>",
    support: "<g transform=\"translate(0.250 -1.132) scale(0.942105)\" stroke-width=\"1.804\"><path d=\"M4.6 13.4V12a7.4 7.4 0 0 1 14.8 0v1.4\"/><rect x=\"2.8\" y=\"12.6\" width=\"4\" height=\"6.6\" rx=\"1.8\"/><rect x=\"17.2\" y=\"12.6\" width=\"4\" height=\"6.6\" rx=\"1.8\"/><path d=\"M19.2 19.2v.4a2.4 2.4 0 0 1-2.4 2.4h-2.2\"/><circle cx=\"12.6\" cy=\"22\" r=\"1.645\" fill=\"currentColor\" stroke=\"none\"/></g>",
    catalog: "<g transform=\"translate(2.156 0.725) scale(0.972826)\" stroke-width=\"1.747\"><rect x=\"2.8\" y=\"3\" width=\"7.2\" height=\"7.2\" rx=\"2\"/><path d=\"M13.2 4.8h8\"/><path d=\"M13.2 8.4h5\"/><rect x=\"2.8\" y=\"13.8\" width=\"7.2\" height=\"7.2\" rx=\"2\"/><path d=\"M13.2 15.6h8\"/><path d=\"M13.2 19.2h5\"/><circle cx=\"6.4\" cy=\"6.6\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g>",
    course: "<g transform=\"translate(-0.162 1.216) scale(0.952128)\" stroke-width=\"1.785\"><path d=\"M12 3.8 2.6 8.6 12 13.4l9.4-4.8z\"/><path d=\"M6.2 10.8v5c0 1.8 2.6 3.2 5.8 3.2s5.8-1.4 5.8-3.2v-5\"/><path d=\"M21.4 8.6v6.4\"/><circle cx=\"12\" cy=\"8.6\" r=\"1.628\" fill=\"currentColor\" stroke=\"none\"/></g>",
    learning: "<g transform=\"translate(-0.201 0.113) scale(1.017045)\" stroke-width=\"1.672\"><path d=\"M6.4 3.2h11.2a1.4 1.4 0 0 1 1.4 1.4v16.2l-7-4.6-7 4.6V4.6a1.4 1.4 0 0 1 1.4-1.4z\"/><circle cx=\"12\" cy=\"9.4\" r=\"1.524\" fill=\"currentColor\" stroke=\"none\"/></g>",
    certificate: "<g transform=\"translate(0.198 -0.336) scale(0.983516)\" stroke-width=\"1.728\"><circle cx=\"12\" cy=\"9\" r=\"6\"/><path d=\"M8.6 13.8 6.9 21.2l5.1-2.6 5.1 2.6-1.7-7.4\"/><circle cx=\"12\" cy=\"9\" r=\"1.576\" fill=\"currentColor\" stroke=\"none\"/></g>",
    moderation: "<g transform=\"translate(0.311 0.797) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M12 2.8 4.2 5.8v5.6c0 4.8 3.2 8.6 7.8 9.8 4.6-1.2 7.8-5 7.8-9.8V5.8z\"/><circle cx=\"12\" cy=\"11.4\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g>",
    link: "<g transform=\"translate(-0.715 -0.718) scale(1.060095)\" stroke-width=\"1.604\"><path d=\"M10 14a4.2 4.2 0 0 0 6 0l3.2-3.2a4.2 4.2 0 0 0-6-6l-1 1\"/><path d=\"M14 10a4.2 4.2 0 0 0-6 0l-3.2 3.2a4.2 4.2 0 0 0 6 6l1-1\"/></g>",
    board: "<g transform=\"translate(0.904 2.048) scale(0.922680)\" stroke-width=\"1.842\"><rect x=\"2.6\" y=\"3\" width=\"6.6\" height=\"18\" rx=\"2\"/><rect x=\"11\" y=\"3\" width=\"4.6\" height=\"11\" rx=\"1.6\"/><rect x=\"17.4\" y=\"3\" width=\"4.6\" height=\"14.4\" rx=\"1.6\"/><circle cx=\"5.9\" cy=\"16.8\" r=\"1.680\" fill=\"currentColor\" stroke=\"none\"/></g>",
    calendar: "<g transform=\"translate(0.282 0.673) scale(0.962366)\" stroke-width=\"1.766\"><rect x=\"3\" y=\"4.4\" width=\"18\" height=\"16.8\" rx=\"3\"/><path d=\"M3 9.6h18\"/><path d=\"M8 2.6v3.6\"/><path d=\"M16 2.6v3.6\"/><circle cx=\"15.6\" cy=\"15.4\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g>",
    people: "<g transform=\"translate(0.883 0.457) scale(0.952128)\" stroke-width=\"1.785\"><rect x=\"2.6\" y=\"4.2\" width=\"18.8\" height=\"15.6\" rx=\"3\"/><circle cx=\"8.6\" cy=\"10.2\" r=\"2.3\" fill=\"currentColor\" stroke=\"none\"/><path d=\"M5.4 16.4a3.2 3.2 0 0 1 6.4 0\"/><path d=\"M14.6 10h3.8\"/><path d=\"M14.6 13.6h2.4\"/></g>",
    opportunity: "<g transform=\"translate(1.603 2.662) scale(0.983516)\" stroke-width=\"1.728\"><path d=\"M5.4 21.2V3\"/><path d=\"M5.4 3.8h12.8l-2.8 4.4 2.8 4.4H5.4\"/><circle cx=\"10.4\" cy=\"8.2\" r=\"1.576\" fill=\"currentColor\" stroke=\"none\"/></g>",
    inbox: "<g transform=\"translate(0.316 -0.859) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M2.8 13.6h4.8l1.6 2.8h5.6l1.6-2.8h4.8\"/><path d=\"M2.8 13.6v4.8a2 2 0 0 0 2 2h14.4a2 2 0 0 0 2-2v-4.8l-2.9-8a2 2 0 0 0-1.9-1.4H7.6a2 2 0 0 0-1.9 1.4z\"/><circle cx=\"12\" cy=\"9.2\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g>",
    alert: "<g transform=\"translate(1.226 -0.929) scale(0.897866)\" stroke-width=\"1.893\"><path d=\"M10.3 4.2a2 2 0 0 1 3.4 0l8 13.8a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3z\"/><path d=\"M12 9.4v4.2\"/><circle cx=\"12\" cy=\"17.2\" r=\"1.726\" fill=\"currentColor\" stroke=\"none\"/></g>",
    star: "<g transform=\"translate(0.707 0.124) scale(0.941115)\" stroke-width=\"1.806\"><path d=\"M12.00 2.60 14.59 9.04 21.51 9.51 16.18 13.96 17.88 20.69 12.00 17.00 6.12 20.69 7.82 13.96 2.49 9.51 9.41 9.04Z\"/><circle cx=\"12\" cy=\"12.9\" r=\"1.647\" fill=\"currentColor\" stroke=\"none\"/></g>",

    /* Daily work reports shared the Tasks checklist, so two adjacent Core
       rows wore one drawing. A clipboard is the day's entry rather than the
       list it reports on; the dot is the line just written. Drawn on the
       same 19.6 cap and 1.7 stroke as the rest. */
    report: "<g transform=\"translate(-0.360 -0.360) scale(1.030000)\" stroke-width=\"1.650\"><path d=\"M8.6 4H6.6a2 2 0 0 0-2 2v13.4a2 2 0 0 0 2 2h10.8a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2\"/><rect x=\"8.6\" y=\"2.4\" width=\"6.8\" height=\"3.4\" rx=\"1.2\"/><path d=\"M8.4 11h7.2\"/><path d=\"M8.4 14.6h4.6\"/><circle cx=\"15.4\" cy=\"17.6\" r=\"1.553\" fill=\"currentColor\" stroke=\"none\"/></g>",

    /* Five workspace destinations are the public sections themselves seen
       from inside: Topics, Essays, the Interactive Lab, Learning Paths and
       the Newsletter. They take the product-set mark exactly as the site
       draws it, transform and all, so a reader who knows the Lab flask from
       the footer finds the same flask on the admin row for it. Copied, not
       redrawn — a near-copy would be a second Lab mark. */
    topic: "<g transform=\"translate(2.282 2.283) scale(1.0407)\" stroke-width=\"1.634\"><rect x=\".75\" y=\".75\" width=\"17.2\" height=\"17.2\" rx=\"3.4\" ry=\"3.4\"/><path d=\"M.85,7.95c3.5,1.5,6,2.3,8.5,2.3s5-.8,8.5-2.3\"/><path d=\"M7.95.85c1.5,3.5,2.3,6,2.3,8.5s-.8,5-2.3,8.5\"/></g>",
    magazine: "<g transform=\"translate(1.971 3.385) scale(1.17763)\" stroke-width=\"1.444\"><path d=\"M8.35,2.33c2-1.3,4.5-1.8,7.6-1.5l-.11.58c-.73,3.91-.7,7.93.11,11.82h0c-3.1-.3-5.6.2-7.6,1.5\"/><path d=\"M8.35,2.33v9.24\"/><path d=\"M8.35,14.73c-2-1.3-4.5-1.8-7.6-1.5h0c.81-3.9.84-7.91.11-11.82l-.11-.58c1.98-.19,3.72-.06,5.23.41\"/><path d=\"M10.38,5.74h3.1\"/><path d=\"M10.38,8.74h2.2\"/><circle cx=\"4.85\" cy=\"7.24\" r=\"1.316\" fill=\"currentColor\" stroke=\"none\"/></g>",
    lab: "<g transform=\"translate(4.844 0.9) scale(0.972826)\" stroke-width=\"1.747\"><path d=\"M4.7.75h5.2\"/><path d=\"M5.9.75c0,8.29.39,6.94-4.03,13.95l-.79,1.25c-.89,1.41.12,3.2,1.8,3.2h9.04c1.68,0,2.69-1.79,1.8-3.2l-.79-1.25c-4.42-7.01-4.03-5.66-4.03-13.95\"/><circle cx=\"7.3\" cy=\"14.8\" r=\"1.593\" fill=\"currentColor\" stroke=\"none\"/></g>",
    path: "<g transform=\"translate(2.353 2.45) scale(0.962366)\" stroke-width=\"1.766\"><path d=\"M4.45,17.15c3-.8,3.2-5.8,5.6-7.2\"/><path d=\"M10.05,9.95c2.4-1.4,2.6-6.4,5.6-7.2\"/><circle cx=\"2.35\" cy=\"17.55\" r=\"1.6\"/><circle cx=\"17.75\" cy=\"2.35\" r=\"1.6\"/><circle cx=\"10.05\" cy=\"9.95\" r=\"1.611\" fill=\"currentColor\" stroke=\"none\"/></g>",
    mail: "<g transform=\"translate(2.332 4.76) scale(0.994444)\" stroke-width=\"1.709\"><path d=\"M1.98,2.26c2.88,5.22,5.41,7.83,7.77,7.83s4.89-2.61,7.77-7.83\"/><path d=\"M18.39,3.84c.47,2.28.48,4.67,0,7.03-.29,1.44-1.47,2.53-2.92,2.73-3.8.51-7.66.51-11.46,0-1.45-.19-2.62-1.27-2.91-2.7-.47-2.28-.48-4.67,0-7.03.29-1.44,1.47-2.53,2.92-2.73,3.8-.51,7.66-.51,11.46,0,1.45.19,2.62,1.27,2.91,2.7Z\"/><circle cx=\"9.75\" cy=\"7.11\" r=\"1.559\" fill=\"currentColor\" stroke=\"none\"/></g>",

    /* The three workspaces. One motif, three fields: a mass at the centre, and
       around it the structure that workspace is. A cube for what the team builds
       and ships, an orbit for the evidence a question gets circled with, a spiral
       for knowledge coming back round deeper on each pass. They read as one
       family at a glance and never as each other, which the marks they replace
       did not: Core borrowed the window it also uses for its own Overview row,
       Research borrowed the Venn that means collaboration everywhere else, and
       Knowledge borrowed the mindmap the Assistant button already draws. */
    'space-core': "<g transform=\"translate(-0.488 -0.488) scale(1.040698)\" stroke-width=\"1.634\"><path d=\"M12 3.4L19.45 7.7L19.45 16.3L12 20.6L4.55 16.3L4.55 7.7Z\"/><path d=\"M12 15.2L12 20.6\"/><path d=\"M14.77 10.4L19.45 7.7\"/><path d=\"M9.23 10.4L4.55 7.7\"/><circle cx=\"12\" cy=\"12\" r=\"1.489\" fill=\"currentColor\" stroke=\"none\"/></g>",
    'space-research': "<g transform=\"translate(0.067 0.881) scale(0.951412)\" stroke-width=\"1.787\"><path d=\"M19.4 12.86C18.58 14.14 17.36 15.38 15.93 16.37C14.49 17.37 12.84 18.12 11.22 18.52C9.61 18.91 8.05 18.95 6.77 18.62C5.48 18.29 4.49 17.6 3.95 16.65C3.4 15.7 3.29 14.5 3.65 13.22C4 11.95 4.82 10.61 5.97 9.41C7.12 8.21 8.59 7.16 10.18 6.41C11.76 5.67 13.44 5.23 14.96 5.16\"/><circle cx=\"20.05\" cy=\"7.35\" r=\"2.2\"/><circle cx=\"12\" cy=\"12\" r=\"1.629\" fill=\"currentColor\" stroke=\"none\"/></g>",
    'space-knowledge': "<g transform=\"translate(-2.735 -0.185) scale(1.118773)\" stroke-width=\"1.52\"><path d=\"M11.69 8.51C12.91 8.16 14.46 8.51 15.51 9.61C16.56 10.71 17.03 12.54 16.46 14.23C15.9 15.91 14.29 17.38 12.27 17.72C10.26 18.07 7.93 17.24 6.51 15.43C5.09 13.62 4.66 10.88 5.67 8.53C6.68 6.17 9.12 4.31 11.93 4.04C14.74 3.77 17.82 5.13 19.56 7.68C21.3 10.23 21.61 13.88 20.1 16.87\"/><circle cx=\"12\" cy=\"12\" r=\"1.385\" fill=\"currentColor\" stroke=\"none\"/></g>",

    /* ---- The method marks ---------------------------------------------------
       Four marks for the four promises on the home page's proof strip:
       sources graded, the case against us, corrections in public, free and
       whole. They were drawn because a redesign proposal had put pasted stock
       glyphs there (a bar chart, a pair of scales, a page, a door) on a
       48-unit box at stroke 2, which drew heavier than every other mark on
       the page and borrowed a bar chart that already means Planning here.

       Each is a thing, not an action, so each carries the accent dot, and the
       dot marks what the promise is about. Graded: three levels as steps, the
       dot on the lowest one, which is the level called Start here. Balance:
       two readings weighed, the dot on the pivot, because the argument turns
       on where you put it. Correction: a pencil and the mark it has just
       made, the dot being the correction itself. Unlocked: the Secure lock
       with its shackle opened, so the two read as one pair and never as two
       unrelated locks. They are the one exception to the size rule below:
       2rem, beside their text, because at 1.25rem over a label they read as
       specks rather than as the head of the promise.

       Fitted by the book's procedure, with one refinement the pencil forced:
       the cap is solved on the measured ink extent rather than on s = 17.9/G.
       That formula assumes every edge of the bounding box carries a stroke
       halo, and the pencil's dot, solid and unstroked, sits on two of them,
       so the formula left it 0.85 under the 19.6 cap. Measuring the ink gives
       the same answer as the formula for the other three. */
    graded: "<g transform=\"translate(-0.835 -2.630) scale(0.994444)\" stroke-width=\"1.709\"><path d=\"M3 20.6V15.6H9V10.6H15V5.6H21V20.6Z\"/><circle cx=\"6\" cy=\"12.9\" r=\"1.559\" fill=\"currentColor\" stroke=\"none\"/></g>",
    balance: "<g transform=\"translate(1.673 1.590) scale(0.860577)\" stroke-width=\"1.975\"><path d=\"M12 7.6V20.4\"/><path d=\"M8 20.4h8\"/><path d=\"M4.4 7.6h15.2\"/><path d=\"M4.4 7.6v4.4\"/><path d=\"M19.6 7.6v4.4\"/><path d=\"M1.6 12h5.6a2.8 2.8 0 0 1-5.6 0z\"/><path d=\"M16.8 12h5.6a2.8 2.8 0 0 1-5.6 0z\"/><circle cx=\"12\" cy=\"4.2\" r=\"1.801\" fill=\"currentColor\" stroke=\"none\"/></g>",
    correction: "<g transform=\"translate(-0.885 -4.025) scale(1.204570)\" stroke-width=\"1.409\"><path d=\"M5.4 18.6 9.29 17.68 17.77 9.2 14.8 6.23 6.32 14.71Z\"/><path d=\"M6.32 14.71 9.29 17.68\"/><path d=\"M12.82 8.21 15.79 11.18\"/><circle cx=\"3.5\" cy=\"20.5\" r=\"1.285\" fill=\"currentColor\" stroke=\"none\"/></g>",
    unlocked: "<g transform=\"translate(0.883 -0.533) scale(0.942619)\" stroke-width=\"1.803\"><rect x=\"3.6\" y=\"10.2\" width=\"16.8\" height=\"11.2\" rx=\"3\"/><path d=\"M7.4 10.2V7a4.6 4.6 0 0 1 8.92-1.57\"/><circle cx=\"12\" cy=\"15.8\" r=\"1.644\" fill=\"currentColor\" stroke=\"none\"/></g>",

    /* ---- The parts of a Topic -----------------------------------------------
       The Topic page's contents rail took the workspace index's row on
       2026-11-12, mark and all, so each of its seven parts needed a mark.
       Two already existed and are used as they are: Essays takes the public
       Essays mark (magazine) and Discussion the workspace's Discussions mark,
       because they are the same places. The five below are new, so two rows
       of the rail never share a drawing.

       Each is a thing, so each carries the dot, and the dot marks what the
       part is about. Video: the playhead on the bar under the screen.
       Timeline: the milestone being read, ringed between the one before and
       the one after, with its caption under it. Viewpoint: where you stand,
       a pin over a scale between two ends. Source: a citation, the dot held
       in square brackets on a page. Related: where this goes next, the dot
       in the second of two tiles the path leads to.

       These were drawn directly on the 24-unit grid at the set's 1.7 stroke
       and centred by their bounding box inside the 19.6 cap, not fitted by
       rasterising the ink centroid as the marks above were. They sit within
       a few tenths of a unit of where that procedure would put them; refit
       them by it if the set is ever re-cut. */
    video: "<g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"3\" width=\"18.8\" height=\"13.8\" rx=\"3.2\"/><path d=\"M10.4 7.4v5l4.3-2.5z\"/><path d=\"M2.6 20.6h4.8\"/><path d=\"M11.2 20.6h10.2\"/><circle cx=\"9.3\" cy=\"20.6\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g>",
    timeline: "<g stroke-width=\"1.7\"><circle cx=\"12\" cy=\"8.4\" r=\"3.4\"/><circle cx=\"12\" cy=\"8.4\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/><circle cx=\"3.9\" cy=\"8.4\" r=\"1.4\"/><circle cx=\"20.1\" cy=\"8.4\" r=\"1.4\"/><path d=\"M5.3 8.4h3.3\"/><path d=\"M15.4 8.4h3.3\"/><path d=\"M7.8 15.4h8.4\"/><path d=\"M9.6 19.2h4.8\"/></g>",
    viewpoint: "<g stroke-width=\"1.7\"><path d=\"M2.6 19h18.8\"/><path d=\"M2.6 16.8v4.4\"/><path d=\"M21.4 16.8v4.4\"/><path d=\"M14 15.2s-4.3-3.8-4.3-7.2a4.3 4.3 0 0 1 8.6 0c0 3.4-4.3 7.2-4.3 7.2z\"/><circle cx=\"14\" cy=\"8\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g>",
    source: "<g stroke-width=\"1.7\"><rect x=\"4.2\" y=\"2.6\" width=\"15.6\" height=\"18.8\" rx=\"2.6\"/><path d=\"M9.2 6.8H7.8v5h1.4\"/><path d=\"M14.8 6.8h1.4v5h-1.4\"/><circle cx=\"12\" cy=\"9.3\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/><path d=\"M7.8 15.4h8.4\"/><path d=\"M7.8 18.2h5\"/></g>",
    related: "<g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"2.6\" width=\"8.4\" height=\"8.4\" rx=\"2.2\"/><rect x=\"13\" y=\"13\" width=\"8.4\" height=\"8.4\" rx=\"2.2\"/><path d=\"M6.8 11v3.4a2.8 2.8 0 0 0 2.8 2.8H13\"/><circle cx=\"17.2\" cy=\"17.2\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/></g>",
    /* The kinds of source in a Topic's Sources list. Paper, Preprint, Policy
       and News already had marks (magazine, notes, balance, discussion); Web
       page borrowed External, the arrow that means "open in a new tab". That
       is an action, drawn at another scale and without the dot, so in a
       column of things it read as a control and as foreign to the set, and it
       said the same thing as the row's own Open button beside it. Web page is
       a thing: a window with its bar, the dot where its address sits, and two
       lines of text under it. Drawn like the Topic parts above, on the grid
       at 1.7 and centred by its bounding box. */
    webpage: "<g stroke-width=\"1.7\"><rect x=\"2.6\" y=\"3.4\" width=\"18.8\" height=\"17.2\" rx=\"3.2\"/><path d=\"M2.6 10.4h18.8\"/><circle cx=\"7\" cy=\"6.9\" r=\"1.55\" fill=\"currentColor\" stroke=\"none\"/><path d=\"M6.6 14.4h10.8\"/><path d=\"M6.6 17.4h6.4\"/></g>",

    /* ---- Pulsar -----------------------------------------------------------
       The workspace assistant's mark is Pulsar's own artwork, not a drawing
       made for the icon set: four quarter-rings, one on each corner of the
       square, around a solid dot. assets/logos/Pulsar_White.svg is the
       source and chat.js draws the same paths, so the rail, the tutor panel
       and the launcher on the public site show one mark.

       It is the one solid mark that was drawn elsewhere, so it is fitted the
       way the book fits solid shapes rather than redrawn as an outline: the
       100-unit artwork scaled to the 17.4 solid cap (0.174) and centred on
       (12, 12). It is point-symmetric, so its ink centroid is its centre and
       no centroid solve is needed. A stroked copy would have been a second
       Pulsar mark. */

    pulsar: "<g transform=\"translate(3.3 3.3) scale(0.174)\" fill=\"currentColor\" stroke=\"none\"><path d=\"M0,50v-20.2c16.46,0,29.8-13.34,29.8-29.8h20.2c0,27.62-22.38,50-50,50Z\"/><path d=\"M50,100h-20.2c0-16.46-13.34-29.8-29.8-29.8v-20.2c27.62,0,50,22.38,50,50Z\"/><path d=\"M100,50c-27.62,0-50-22.38-50-50h20.2c0,16.46,13.34,29.8,29.8,29.8v20.2Z\"/><path d=\"M70.2,100h-20.2c0-27.62,22.38-50,50-50v20.2c-16.46,0-29.8,13.34-29.8,29.8Z\"/><circle cx=\"50\" cy=\"50\" r=\"10.1\"/></g>",

    plus: "<g transform=\"translate(-2.099 -2.094) scale(1.174958)\" stroke-width=\"1.447\"><path d=\"M12 4.4v15.2\"/><path d=\"M4.4 12h15.2\"/></g>",
    /* The one mark where the centroid rule had to give way. Fitting solves the
       ink centroid onto (12, 12), and an arrow carries almost all of its ink in
       the head: solving the centroid centres the weight and leaves the drawing
       itself sitting 2.4 units left of frame centre. That is invisible on a bare
       glyph in a row of text and unmissable the moment the mark is dropped into a
       circular plate, which is what the dashboard does with it — the shaft runs
       out of the disc on one side and leaves a crescent of ground on the other. So this
       one is fitted on its bounding box instead. Scale and stroke are untouched:
       the extent is still the common 19.6 cap and the stroke still draws at 1.7.
       Only the translate moved, to put the tip-to-tail span symmetric about 12. */
    arrow: "<g transform=\"translate(-0.406 -0.406) scale(1.033855)\" stroke-width=\"1.644\"><path d=\"M3.4 12h17.2\"/><path d=\"m14.2 5.6 6.4 6.4-6.4 6.4\"/></g>",
    external: "<g transform=\"translate(-8.982 -3.969) scale(1.533503)\" stroke-width=\"1.109\"><path d=\"M6.2 17.8 17.8 6.2\"/><path d=\"M8.6 6.2h9.2v9.2\"/></g>",
    close: "<g transform=\"translate(-3.700 -3.704) scale(1.313744)\" stroke-width=\"1.294\"><path d=\"m5.2 5.2 13.6 13.6\"/><path d=\"m18.8 5.2-13.6 13.6\"/></g>",
    chevron: "<g transform=\"translate(-3.054 -2.465) scale(1.209200)\" stroke-width=\"1.406\"><path d=\"m9 4.6 7.4 7.4L9 19.4\"/></g>",
    check: "<g transform=\"translate(-0.793 -1.901) scale(1.060362)\" stroke-width=\"1.603\"><path d=\"m3.6 12.6 5.6 5.6L20.4 6.4\"/></g>",
    search: "<g transform=\"translate(0.287 0.291) scale(1.000150)\" stroke-width=\"1.700\"><circle cx=\"10.6\" cy=\"10.6\" r=\"7.4\"/><path d=\"m16 16 5 5\"/></g>",
    more: "<g transform=\"translate(0.048 0.047) scale(1.000167)\" stroke-width=\"1.700\"><circle cx=\"12\" cy=\"4.6\" r=\"1.55\"/><circle cx=\"12\" cy=\"12\" r=\"1.55\"/><circle cx=\"12\" cy=\"19.4\" r=\"1.55\"/></g>",
    filter: "<g transform=\"translate(0.380 2.683) scale(0.968399)\" stroke-width=\"1.755\"><path d=\"M2.8 5.2h18.4\"/><path d=\"M6.2 12h11.6\"/><path d=\"M9.6 18.8h4.8\"/></g>",
    /* The theme control is the one mark that has to say both states at once.
       The drawing it replaces said them by stacking two: a crescent whose far
       limb was cut with a second, slightly larger arc, and three sun rays on
       the side the crescent left open. At 1.25rem the rays read as specks, the
       cut limb as a wobble, and the mark lost the flat geometry the rest of
       the set is built from.

       This is one circle instead, split on its own vertical diameter: the near
       half open, the far half solid. Both states are the same disc, which is
       what a theme is — one page, two grounds — and the split edge is exact
       rather than fitted, so nothing about it softens as it scales down.

       It sits a step under the outline cap of 19.6 rather than on it, at 18.5:
       half its area is solid, and the book drops a fully solid mark to 17.4
       for exactly that reason, so a half-and-half one lands between the two.
       No accent dot: this is an interface control, not a thing. */
    theme: "<g transform=\"translate(1.043 1.043) scale(0.913043)\" stroke-width=\"1.862\"><circle cx=\"12\" cy=\"12\" r=\"9.2\"/><path d=\"M12 2.8a9.2 9.2 0 0 1 0 18.4z\" fill=\"currentColor\" stroke=\"none\"/></g>"
  };

  /* One <svg> wrapper for every mark: fill and stroke inherit currentColor so
     the row, button or plate decides the colour, never the icon. */
  function icon(name, cls) {
    var g = marks[name] || marks.overview;
    return '<svg class="' + (cls || 'g-wi') + '" viewBox="0 0 24 24" aria-hidden="true" ' +
      'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" ' +
      'shape-rendering="geometricPrecision">' + g + '</svg>';
  }

  function has(name) { return Object.prototype.hasOwnProperty.call(marks, name); }

  window.GravitasIcons = { icon: icon, has: has, names: Object.keys(marks) };
})();
