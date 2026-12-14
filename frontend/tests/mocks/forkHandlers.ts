/**
 * Fork: default MSW handlers for the library-root and series-group routes.
 * Empty answers keep the dialogs in their typed-folder fallback.
 */
import { http, HttpResponse } from "msw";

export const forkHandlers = [
  http.get("/api/series/:comicId/folder-options", () =>
    HttpResponse.json({
      automatic: null,
      current: null,
      override: false,
      options: [],
    }),
  ),
  http.get("/api/library-roots", () =>
    HttpResponse.json({ roots: [], comic_default: null, manga_default: null }),
  ),
  http.get("/api/series/:comicId/series-group", () =>
    HttpResponse.json({ value: null, source: null, chosen: false }),
  ),
  http.get("/api/series/:comicId/group-folder", () =>
    HttpResponse.json({
      enabled: true,
      manga: false,
      search_group: null,
      format: null,
      group: null,
      source: null,
      group_year: null,
      group_year_source: null,
      container: null,
      series: null,
      members: [],
      to_move: 0,
    }),
  ),
  http.post("/api/group-folder/preview", () =>
    HttpResponse.json({
      enabled: true,
      group: null,
      group_year: null,
      folder: null,
      members: 0,
    }),
  ),
];
