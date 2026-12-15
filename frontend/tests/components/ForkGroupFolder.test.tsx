/**
 * Fork: group folders. The series page card that moves a group's collected
 * editions into one folder, and the add dialog's "Put it in the group folder".
 */
import { describe, expect, it } from "vitest";
import { waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "../mocks/server";
import { render, screen } from "../test-utils";
import SearchAddButton from "@/components/search/SearchAddButton";
import { GroupFolderPanel } from "@/components/series/GroupFolderPanel";
import type { GroupFolderPlan } from "@/hooks/useSeriesPlacement";
import type { SearchResult } from "@/types";

const CONTAINER =
  "/data/read/comics-collected/Dark Horse/[1996] Blade of the Immortal TPB";

function member(
  id: string,
  name: string,
  year: string,
  extra: Partial<GroupFolderPlan> = {},
): GroupFolderPlan {
  return {
    comic_id: id,
    name: `Blade of the Immortal: ${name}`,
    year,
    type: "TPB",
    group: "Blade of the Immortal",
    source: "collects",
    needs_confirmation: false,
    current: `/data/read/comics-collected/Dark Horse/[${year}] Blade of the Immortal ${name} TPB`,
    target: `${CONTAINER}/[${year}] ${name}`,
    status: "move",
    reason: null,
    ...extra,
  };
}

function groupView(members: GroupFolderPlan[]) {
  return {
    enabled: true,
    manga: false,
    search_group: "Blade of the Immortal",
    content_type: "comic",
    format: "$Publisher/[$GroupYear] $Group $Type/[$Year] $Subtitle",
    group: "Blade of the Immortal",
    source: "collects",
    group_year: "1996",
    group_year_source: "series",
    group_type: "TPB",
    group_type_source: "members",
    container: CONTAINER,
    series: members[0],
    members,
    to_move: members.filter((m) => m.status === "move").length,
  };
}

describe("Group folder card", () => {
  it("stays hidden when the series has no group", async () => {
    render(<GroupFolderPanel comicId="1" />);
    await waitFor(() => expect(screen.queryByText("Group folder")).toBeNull());
  });

  it("moves the chosen members and leaves the rest", async () => {
    const sent: unknown[] = [];
    const members = [
      member("40287", "Blood of a Thousand", "1996"),
      member("40288", "Cry of the Worm", "1997"),
      member("40289", "Dreamsong", "1998", { status: "in_place" }),
    ];
    server.use(
      http.get("/api/series/:comicId/group-folder", () =>
        HttpResponse.json(groupView(members)),
      ),
      http.post("/api/series/:comicId/group-folder", async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          group: "Blade of the Immortal",
          moved: 1,
          errors: 0,
          results: [],
        });
      }),
    );
    const user = userEvent.setup();
    render(<GroupFolderPanel comicId="40287" />);

    expect(await screen.findByText(CONTAINER)).toBeTruthy();
    expect(screen.getByText("1 of 3 in place")).toBeTruthy();

    await user.click(
      screen.getByRole("button", { name: "Move to group folder…" }),
    );
    const worm = await screen.findByRole("checkbox", {
      name: /Cry of the Worm/,
    });
    expect((worm as HTMLInputElement).checked).toBe(true);
    expect(
      (
        screen.getByRole("checkbox", {
          name: /Dreamsong/,
        }) as HTMLInputElement
      ).disabled,
    ).toBe(true);

    await user.click(worm);
    await user.click(screen.getByRole("button", { name: "Move 1 series" }));

    await waitFor(() =>
      expect(sent).toEqual([{ comic_ids: ["40287"], confirm: false }]),
    );
  });

  it("asks to confirm a group that comes only from the name", async () => {
    const sent: unknown[] = [];
    server.use(
      http.get("/api/series/:comicId/group-folder", () =>
        HttpResponse.json(
          groupView([
            member("40287", "Blood of a Thousand", "1996", {
              source: "name",
              needs_confirmation: true,
            }),
          ]),
        ),
      ),
      http.post("/api/series/:comicId/group-folder", async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          group: "Blade of the Immortal",
          moved: 1,
          errors: 0,
          results: [],
        });
      }),
    );
    const user = userEvent.setup();
    render(<GroupFolderPanel comicId="40287" />);

    await user.click(
      await screen.findByRole("button", { name: "Move to group folder…" }),
    );
    const moveButton = await screen.findByRole("button", {
      name: "Move 1 series",
    });
    expect((moveButton as HTMLButtonElement).disabled).toBe(true);

    await user.click(
      screen.getByRole("checkbox", {
        name: /These series really belong to Blade of the Immortal/,
      }),
    );
    await user.click(moveButton);

    await waitFor(() =>
      expect(sent).toEqual([{ comic_ids: ["40287"], confirm: true }]),
    );
  });

  it("saves the group folder year", async () => {
    const sent: unknown[] = [];
    server.use(
      http.get("/api/series/:comicId/group-folder", () =>
        HttpResponse.json(
          groupView([member("40287", "Blood of a Thousand", "1996")]),
        ),
      ),
      http.put("/api/series-groups/year", async ({ request }) => {
        const body = await request.json();
        sent.push(body);
        return HttpResponse.json(body);
      }),
    );
    const user = userEvent.setup();
    render(<GroupFolderPanel comicId="40287" />);

    await user.click(
      await screen.findByRole("button", { name: "Year and type" }),
    );
    const input = await screen.findByLabelText("Year");
    expect((screen.getByLabelText("Type") as HTMLInputElement).value).toBe(
      "TPB",
    );
    await user.clear(input);
    await user.type(input, "1997");
    await user.click(screen.getByRole("button", { name: "Save year" }));

    await waitFor(() =>
      expect(sent).toEqual([
        { group: "Blade of the Immortal", year: "1997", type: "TPB" },
      ]),
    );
  });
});

describe("Add into the group folder", () => {
  const dreamsong = {
    comicid: "40289",
    id: "40289",
    name: "Blade of the Immortal: Dreamsong",
    publisher: "Dark Horse",
    comicyear: "1998",
  } as SearchResult;

  function setup(members: number) {
    const sent: { path: string; body: unknown }[] = [];
    server.use(
      http.get("/api/library-roots", () =>
        HttpResponse.json({
          roots: ["/data/read/comics", "/data/read/comics-collected"],
          comic_default: "/data/read/comics",
          manga_default: null,
        }),
      ),
      http.post("/api/group-folder/preview", async ({ request }) => {
        const body = (await request.json()) as { root: string };
        return HttpResponse.json({
          enabled: true,
          group: "Blade of the Immortal",
          group_year: "1996",
          folder: `${body.root}/Dark Horse/[1996] Blade of the Immortal TPB/[1998] Dreamsong`,
          members,
        });
      }),
      http.post("/api/group-folder/on-add", async ({ request }) => {
        sent.push({ path: "on-add", body: await request.json() });
        return HttpResponse.json({});
      }),
      http.post("/api/search/add", async ({ request }) => {
        sent.push({ path: "add", body: await request.json() });
        return HttpResponse.json({ success: true, comicid: "40289" });
      }),
    );
    return sent;
  }

  it("asks for the group folder before adding when the group has members", async () => {
    const sent = setup(2);
    const user = userEvent.setup();
    render(<SearchAddButton comic={dreamsong} contentType="comic" />);

    await user.click(
      screen.getByRole("button", {
        name: "Add Blade of the Immortal: Dreamsong to a chosen folder",
      }),
    );
    await user.click(
      await screen.findByRole("radio", {
        name: /\/data\/read\/comics-collected\/…/,
      }),
    );
    const option = await screen.findByRole("checkbox", {
      name: /Put it in the Blade of the Immortal group folder/,
    });
    await waitFor(() =>
      expect((option as HTMLInputElement).checked).toBe(true),
    );
    expect(
      screen.getByText(
        "/data/read/comics-collected/Dark Horse/[1996] Blade of the Immortal TPB/[1998] Dreamsong",
      ),
    ).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Add comic" }));

    await waitFor(() =>
      expect(sent).toEqual([
        {
          path: "on-add",
          body: { comic_id: "40289", group: "Blade of the Immortal" },
        },
        {
          path: "add",
          body: { id: "40289", root: "/data/read/comics-collected" },
        },
      ]),
    );
  });

  it("leaves the option off for a group with no members yet", async () => {
    const sent = setup(0);
    const user = userEvent.setup();
    render(<SearchAddButton comic={dreamsong} contentType="comic" />);

    await user.click(
      screen.getByRole("button", {
        name: "Add Blade of the Immortal: Dreamsong to a chosen folder",
      }),
    );
    const option = await screen.findByRole("checkbox", {
      name: /Put it in the Blade of the Immortal group folder/,
    });
    expect((option as HTMLInputElement).checked).toBe(false);
    await user.click(screen.getByRole("button", { name: "Add comic" }));

    await waitFor(() =>
      expect(sent).toEqual([{ path: "add", body: { id: "40289" } }]),
    );
  });
});

describe("Add collected editions", () => {
  const editions = {
    group: "Blade of the Immortal",
    root: "/data/read/comics-collected",
    roots: ["/data/read/comics", "/data/read/comics-collected"],
    publishers: ["dark horse"],
    content_type: "comic",
    suggested: 2,
    results: [
      {
        comic_id: "40289",
        name: "Blade of the Immortal: Dreamsong",
        year: "1998",
        publisher: "Dark Horse",
        issues: 1,
        type: "TPB",
        status: "suggested",
        folder: `${CONTAINER}/[1998] Dreamsong`,
      },
      {
        comic_id: "40290",
        name: "Blade of the Immortal: On Silent Wings",
        year: "1999",
        publisher: "Dark Horse",
        issues: 1,
        type: "TPB",
        status: "suggested",
        folder: `${CONTAINER}/[1999] On Silent Wings`,
      },
      {
        comic_id: "70000",
        name: "Blade of the Immortal: Omnibus",
        year: "2016",
        publisher: "Kodansha",
        issues: 10,
        type: "TPB",
        status: "other_publisher",
        folder: `${CONTAINER}/[2016] Omnibus`,
      },
      {
        comic_id: "40287",
        name: "Blade of the Immortal: Blood of a Thousand",
        year: "1996",
        publisher: "Dark Horse",
        issues: 1,
        type: "TPB",
        status: "in_library",
        folder: null,
      },
    ],
  };

  function setup(view: object) {
    const sent: unknown[] = [];
    server.use(
      http.get("/api/series/:comicId/group-folder", () =>
        HttpResponse.json(view),
      ),
      http.post("/api/series/:comicId/group-editions/search", () =>
        HttpResponse.json(editions),
      ),
      http.post(
        "/api/series/:comicId/group-editions/add",
        async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json({
            group: "Blade of the Immortal",
            root: "/data/read/comics-collected",
            queued: ["40289", "70000"],
            failed: [],
          });
        },
      ),
    );
    return sent;
  }

  it("is offered on the main series before any edition is in the library", async () => {
    setup({
      ...groupView([member("40287", "Blood of a Thousand", "1996")]),
      group: null,
      members: [],
    });
    render(<GroupFolderPanel comicId="9069" />);
    expect(
      await screen.findByText(
        /No collected editions of Blade of the Immortal in the library yet/,
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Add collected editions…" }),
    ).toBeTruthy();
  });

  it("starts with the suggestions ticked and adds the chosen ones under the chosen root", async () => {
    const sent = setup(
      groupView([member("40287", "Blood of a Thousand", "1996")]),
    );
    const user = userEvent.setup();
    render(<GroupFolderPanel comicId="40287" />);

    await user.click(
      await screen.findByRole("button", { name: "Add collected editions…" }),
    );
    const dreamsong = await screen.findByRole("checkbox", {
      name: /Dreamsong/,
    });
    expect((dreamsong as HTMLInputElement).checked).toBe(true);
    const omnibus = screen.getByRole("checkbox", { name: /Omnibus/ });
    expect((omnibus as HTMLInputElement).checked).toBe(false);
    expect(
      (
        screen.getByRole("checkbox", {
          name: /Blood of a Thousand/,
        }) as HTMLInputElement
      ).disabled,
    ).toBe(true);

    await user.click(screen.getByRole("checkbox", { name: /On Silent Wings/ }));
    await user.click(omnibus);
    await user.selectOptions(screen.getByRole("combobox"), "/data/read/comics");
    expect(
      screen.getByText(
        "/data/read/comics/Dark Horse/[1996] Blade of the Immortal TPB/[1998] Dreamsong",
      ),
    ).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Add 2 series" }));

    await waitFor(() =>
      expect(sent).toEqual([
        {
          comic_ids: ["40289", "70000"],
          root: "/data/read/comics",
          content_type: "comic",
        },
      ]),
    );
  });

  it("catalogs the editions as manga when the series is manga", async () => {
    const sent = setup({
      ...groupView([member("40287", "Blood of a Thousand", "1996")]),
      content_type: "manga",
    });
    server.use(
      http.post("/api/series/:comicId/group-editions/search", () =>
        HttpResponse.json({ ...editions, content_type: "manga" }),
      ),
    );
    const user = userEvent.setup();
    render(<GroupFolderPanel comicId="40287" />);

    await user.click(
      await screen.findByRole("button", { name: "Add collected editions…" }),
    );
    const manga = await screen.findByRole("radio", { name: "Manga" });
    expect((manga as HTMLInputElement).checked).toBe(true);
    await user.click(screen.getByRole("button", { name: "Add 2 series" }));

    await waitFor(() =>
      expect(sent).toEqual([
        {
          comic_ids: ["40289", "40290"],
          root: "/data/read/comics-collected",
          content_type: "manga",
        },
      ]),
    );
  });
});
