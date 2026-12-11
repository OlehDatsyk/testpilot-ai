import { useQuery } from "@tanstack/react-query";
import { ImageOff, Loader2 } from "lucide-react";
import { useEffect, useMemo } from "react";
import { fetchBlob } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";

/** A private screenshot, fetched with the in-memory token and shown through a blob: URL (never a public link). */
export function Screenshot({ artifactId, label, onOpen }: { artifactId: string; label: string; onOpen?: () => void }) {
  const { id, path } = useWorkspace();
  const blob = useQuery({
    queryKey: ["ws", id, "artifact", artifactId],
    queryFn: async () => (await fetchBlob(path(`/artifacts/${artifactId}`))).blob,
    staleTime: Infinity,
    gcTime: 5 * 60_000,
  });
  const url = useMemo(() => (blob.data ? URL.createObjectURL(blob.data) : null), [blob.data]);
  useEffect(() => () => (url ? URL.revokeObjectURL(url) : undefined), [url]);
  if (blob.isPending)
    return (
      <div className="flex aspect-video items-center justify-center rounded-lg border border-border bg-muted" role="status" aria-label={`Loading ${label}`}>
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  if (!url)
    return (
      <div className="flex aspect-video items-center justify-center gap-2 rounded-lg border border-border bg-muted text-sm text-muted-foreground">
        <ImageOff className="size-4" /> Screenshot unavailable
      </div>
    );
  const img = <img src={url} alt={label} className="w-full rounded-lg border border-border" />;
  return onOpen ? (
    <button onClick={onOpen} className="block w-full cursor-zoom-in" aria-label={`Enlarge ${label}`}>
      {img}
    </button>
  ) : (
    img
  );
}
