/**
 * Fork: library-root folder choices, the ComicInfo series group, and
 * renaming or re-tagging a series' files.
 * Kept in its own module so upstream hooks stay untouched.
 */
import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { apiRequest } from "@/lib/api";

export interface FolderOption {
  root: string;
  folder: string;
  automatic: boolean;
}

export interface FolderOptions {
  automatic: string | null;
  current: string | null;
  override: boolean;
  options: FolderOption[];
}

export interface LibraryRoots {
  roots: string[];
  comic_default: string | null;
  manga_default: string | null;
}

export type SeriesGroupSource =
  "chosen" | "none" | "collects" | "name" | "parent" | null;

export interface SeriesGroup {
  value: string | null;
  source: SeriesGroupSource;
  chosen: boolean;
}

export function useFolderOptions(
  comicId: string,
  enabled: boolean,
): UseQueryResult<FolderOptions> {
  return useQuery({
    queryKey: ["series", comicId, "folder-options"],
    queryFn: () =>
      apiRequest<FolderOptions>("GET", `/api/series/${comicId}/folder-options`),
    enabled,
  });
}

export function useLibraryRoots(
  enabled: boolean,
): UseQueryResult<LibraryRoots> {
  return useQuery({
    queryKey: ["library-roots"],
    queryFn: () => apiRequest<LibraryRoots>("GET", "/api/library-roots"),
    enabled,
    staleTime: 60_000,
  });
}

export function useSeriesGroup(comicId: string): UseQueryResult<SeriesGroup> {
  return useQuery({
    queryKey: ["series", comicId, "series-group"],
    queryFn: () =>
      apiRequest<SeriesGroup>("GET", `/api/series/${comicId}/series-group`),
  });
}

export interface SeriesGroupInput {
  comicId: string;
  /** A name, "" for no group, or null to work it out again. */
  value: string | null;
}

export function useUpdateSeriesGroup(): UseMutationResult<
  SeriesGroup,
  Error,
  SeriesGroupInput
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ comicId, value }) =>
      apiRequest<SeriesGroup>("PATCH", `/api/series/${comicId}/series-group`, {
        value,
      }),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["series"] });
    },
  });
}

export type RenameStatus = "rename" | "unchanged" | "conflict";

export interface RenameItem {
  issue_id: string;
  table: "issues" | "annuals";
  number: string | null;
  folder: string;
  current: string;
  proposed: string;
  status: RenameStatus;
}

export interface RenamePlan {
  content_type: "comic" | "manga";
  items: RenameItem[];
  to_rename: number;
  conflicts: number;
}

export interface RenameResult {
  success: boolean;
  renamed: number;
  conflicts: number;
  files: { issue_id: string; from: string; to: string }[];
  errors: string[];
}

export interface SeriesFilesInput {
  comicId: string;
  /** The issues to act on; omitted for the whole series. */
  issueIds?: string[];
}

function filesBody(issueIds?: string[]) {
  return issueIds ? { issue_ids: issueIds } : {};
}

export function useRenamePreview(
  { comicId, issueIds }: SeriesFilesInput,
  enabled: boolean,
): UseQueryResult<RenamePlan> {
  return useQuery({
    queryKey: ["rename-preview", comicId, issueIds ?? "all"],
    queryFn: () =>
      apiRequest<RenamePlan>(
        "POST",
        `/api/series/${comicId}/rename-preview`,
        filesBody(issueIds),
      ),
    enabled,
    gcTime: 0,
    staleTime: 0,
  });
}

export function useRenameFiles(): UseMutationResult<
  RenameResult,
  Error,
  SeriesFilesInput
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ comicId, issueIds }) =>
      apiRequest<RenameResult>(
        "POST",
        `/api/series/${comicId}/rename`,
        filesBody(issueIds),
      ),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["series"] });
    },
  });
}

/** Re-tag the whole series, or only the given issues. */
export function useRetagFiles(): UseMutationResult<
  unknown,
  Error,
  SeriesFilesInput
> {
  return useMutation({
    mutationFn: ({ comicId, issueIds }) =>
      issueIds
        ? apiRequest("POST", "/api/metadata/metatag/bulk", {
            comic_id: comicId,
            issue_ids: issueIds,
          })
        : apiRequest("POST", "/api/metadata/metatag/group", {
            comic_id: comicId,
          }),
  });
}

// ---------------------------------------------------------------------------
// Group folders: a group's collected editions side by side in one folder.
// ---------------------------------------------------------------------------

export type GroupFolderStatus = "move" | "in_place" | "not_eligible";

export interface GroupFolderPlan {
  comic_id: string;
  name: string | null;
  year: string | null;
  type: string | null;
  group: string | null;
  source: SeriesGroupSource;
  needs_confirmation: boolean;
  current: string | null;
  target: string | null;
  status: GroupFolderStatus;
  reason: string | null;
}

export interface GroupFolderView {
  enabled: boolean;
  manga: boolean;
  /** The group "Add collected editions" searches for. */
  search_group: string | null;
  /** How this series is catalogued; ComicVine series catalogued as manga keep a group folder. */
  content_type: "comic" | "manga";
  format: string | null;
  group: string | null;
  source: SeriesGroupSource;
  group_year: string | null;
  group_year_source: "saved" | "series" | "members" | null;
  /** The edition type in the group folder's name (TPB, HC, …), the same for every member. */
  group_type: string | null;
  group_type_source: "saved" | "members" | "default" | null;
  container: string | null;
  series: GroupFolderPlan;
  members: GroupFolderPlan[];
  to_move: number;
}

export interface GroupFolderMoveResult {
  group: string;
  moved: number;
  errors: number;
  results: {
    comic_id: string;
    name: string | null;
    target: string | null;
    status: "moved" | "in_place" | "skipped" | "error";
    reason?: string;
    files_moved?: number;
  }[];
}

export interface GroupFolderPreview {
  enabled: boolean;
  group: string | null;
  group_year: string | null;
  folder: string | null;
  members: number;
}

export interface GroupFolderPreviewInput {
  name: string;
  publisher?: string | null;
  year?: string | null;
  root?: string | null;
}

export function useGroupFolder(
  comicId: string,
): UseQueryResult<GroupFolderView> {
  return useQuery({
    queryKey: ["series", comicId, "group-folder"],
    queryFn: () =>
      apiRequest<GroupFolderView>("GET", `/api/series/${comicId}/group-folder`),
  });
}

export interface GroupFolderMoveInput {
  comicId: string;
  comicIds: string[];
  /** Record a group worked out from the name as chosen, so those series can move. */
  confirm: boolean;
}

export function useMoveToGroupFolder(): UseMutationResult<
  GroupFolderMoveResult,
  Error,
  GroupFolderMoveInput
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ comicId, comicIds, confirm }) =>
      apiRequest<GroupFolderMoveResult>(
        "POST",
        `/api/series/${comicId}/group-folder`,
        { comic_ids: comicIds, confirm },
      ),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["series"] });
    },
  });
}

export interface GroupYearInput {
  group: string;
  /** Four digits, or null to work the year and type out again. */
  year: string | null;
  type?: string | null;
}

export function useSetGroupYear(): UseMutationResult<
  GroupYearInput,
  Error,
  GroupYearInput
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ group, year, type }) =>
      apiRequest<GroupYearInput>(
        "PUT",
        "/api/series-groups/year",
        type ? { group, year, type } : { group, year },
      ),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["series"] });
    },
  });
}

export function useGroupFolderPreview(
  input: GroupFolderPreviewInput,
  enabled: boolean,
): UseQueryResult<GroupFolderPreview> {
  return useQuery({
    queryKey: ["group-folder-preview", input],
    queryFn: () =>
      apiRequest<GroupFolderPreview>(
        "POST",
        "/api/group-folder/preview",
        input,
      ),
    enabled: enabled && Boolean(input.name),
    staleTime: 30_000,
  });
}

/** Ask for a series about to be added to go into ``group``'s folder once it is added. */
export function requestGroupFolderOnAdd(comicId: string, group: string) {
  return apiRequest<{ comic_id: string; group: string }>(
    "POST",
    "/api/group-folder/on-add",
    { comic_id: comicId, group },
  );
}

// ---------------------------------------------------------------------------
// Adding a group's collected editions from ComicVine in one go.
// ---------------------------------------------------------------------------

export type GroupEditionStatus =
  "suggested" | "other_publisher" | "in_library" | "other_name" | "same_name";

export interface GroupEdition {
  comic_id: string;
  name: string;
  year: string | null;
  publisher: string | null;
  issues: number | string | null;
  type: string | null;
  status: GroupEditionStatus;
  folder: string | null;
}

export interface GroupEditionsSearch {
  group: string;
  root: string | null;
  roots: string[];
  publishers: string[];
  content_type: "comic" | "manga";
  suggested: number;
  results: GroupEdition[];
}

export interface GroupEditionsAdded {
  group: string;
  root: string | null;
  content_type: "comic" | "manga";
  queued: string[];
  failed: { comic_id: string; reason: string }[];
}

/** One ComicVine search per open dialog; folders are shown under the default root. */
export function useGroupEditionsSearch(
  comicId: string,
  enabled: boolean,
): UseQueryResult<GroupEditionsSearch> {
  return useQuery({
    queryKey: ["group-editions", comicId],
    queryFn: () =>
      apiRequest<GroupEditionsSearch>(
        "POST",
        `/api/series/${comicId}/group-editions/search`,
        {},
      ),
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function useAddGroupEditions(): UseMutationResult<
  GroupEditionsAdded,
  Error,
  {
    comicId: string;
    comicIds: string[];
    root: string | null;
    contentType: "comic" | "manga";
  }
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ comicId, comicIds, root, contentType }) =>
      apiRequest<GroupEditionsAdded>(
        "POST",
        `/api/series/${comicId}/group-editions/add`,
        root
          ? { comic_ids: comicIds, root, content_type: contentType }
          : { comic_ids: comicIds, content_type: contentType },
      ),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["group-editions"] });
    },
  });
}
