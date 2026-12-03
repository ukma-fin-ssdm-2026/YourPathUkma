// Використання ШІ: Codex додав скачування, діагностику та повторну обробку для #290.
import { useMutation } from "@tanstack/react-query";
import { requestBlob } from "../../api/client";
import type { DeaneryDocument } from "../../api/types";
import { formatBytes } from "../../lib/bytes";
import { saveBlob } from "../../lib/download";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { useDeaneryDocument, useRetryDocument } from "./useDeanery";

const STATUS = {
  pending: { tone: "warn", label: "Розпізнаємо…" },
  parsed: { tone: "ok", label: "Розпізнано" },
  failed: { tone: "bad", label: "Не розпізнано" },
} as const;

export function DocumentCard({
  doc,
  selected,
  pollMs,
  onSelect,
  onDelete,
}: {
  doc: DeaneryDocument;
  selected: boolean;
  pollMs?: number;
  onSelect: (id: number) => void;
  onDelete: (doc: DeaneryDocument) => void;
}) {
  // Поки документ розпізнається, цей хук опитує сервер; готовий статус береться з нього.
  const live = useDeaneryDocument(doc.parse_status === "pending" ? doc.id : null, { pollMs });
  const current = live.data ?? doc;
  const retry = useRetryDocument(doc.id);
  const download = useMutation({
    mutationFn: async () => {
      const { blob, filename } = await requestBlob(`/deanery-documents/${doc.id}/file`);
      saveBlob(blob, filename ?? doc.original_filename);
    },
  });
  const status = STATUS[current.parse_status];
  return (
    <div
      data-testid={`doc-${doc.id}`}
      className={
        "pop-in grid grid-cols-[auto_1fr_auto] items-center gap-3.5 rounded-xl border bg-surface px-4 py-3.5 transition-colors duration-200 ease-out " +
        (selected ? "border-cobalt" : "border-rule")
      }
    >
      <div
        aria-hidden="true"
        className="grid h-12 w-10 place-items-center rounded-md bg-paper font-display text-[11px] text-ink-2 ring-1 ring-inset ring-rule"
      >
        {current.mime_type.toUpperCase()}
      </div>
      <div className="min-w-0">
        <button
          type="button"
          onClick={() => onSelect(doc.id)}
          className="max-w-full break-words text-left font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
        >
          {current.original_filename}
        </button>{" "}
        <Badge tone={status.tone}>{status.label}</Badge>
        <small className="block text-ink-2">{formatBytes(current.size_bytes)}</small>
        {current.parse_status === "pending" && (
          <div aria-hidden="true" className="mt-2 grid gap-1.5">
            <i className="block h-2.5 w-3/5 shimmer rounded-full bg-rule" />
            <i className="block h-2.5 w-2/5 shimmer rounded-full bg-rule" />
          </div>
        )}
        {current.parse_status === "failed" && (
          <div className="mt-1 grid gap-2">
            <p className="text-sm text-bad">{current.parse_error}</p>
            {current.parse_rows?.map((row, index) =>
              row.error ? (
                <p key={index} className="break-words text-sm">
                  {row.raw_title || row.raw_row} · {row.error}
                </p>
              ) : null,
            )}
            <Button size="sm" disabled={retry.isPending} onClick={() => retry.mutate()}>
              Повторити розпізнавання
            </Button>
            {retry.isError && <p role="alert">Не вдалося запустити розпізнавання повторно.</p>}
          </div>
        )}
      </div>
      <div className="grid gap-2">
        <Button size="sm" disabled={download.isPending} onClick={() => download.mutate()}>
          Скачати
        </Button>
        {download.isError && <p role="alert">Не вдалося скачати файл.</p>}
        <Button
          variant="danger"
          size="sm"
          disabled={current.parse_status === "pending"}
          onClick={() => onDelete(current)}
        >
          Видалити
        </Button>
      </div>
    </div>
  );
}
