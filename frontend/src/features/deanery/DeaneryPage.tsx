// Використання ШІ: Codex виправив #220; перевірка: регресії Vitest, ESLint і TypeScript.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: upload.test.tsx, documents.test.tsx.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useConfig } from "../../api/config";
import { ApiError, formatRetryAfter } from "../../api/errors";
import type { DeaneryDocument } from "../../api/types";
import { Card } from "../../ui/Card";
import { ConfirmDialog } from "../plans/ConfirmDialog";
import { planYearFromParam } from "../../lib/planParams";
import { DocumentCard } from "./DocumentCard";
import { Dropzone } from "./Dropzone";
import { NormativePanel } from "./NormativePanel";
import {
  useDeaneryDocument,
  useDeaneryDocuments,
  useDeleteDocument,
  useUploadDocument,
} from "./useDeanery";

const DEFAULT_MAX_BYTES = 10_485_760;

function uploadMessage(error: ApiError): string {
  if (error.status === 413) return "Файл завеликий: максимум 10 МБ";
  if (error.status === 415) return "Підтримуються лише PDF і DOCX";
  if (error.status === 429) {
    const wait = formatRetryAfter(error.retryAfter);
    return wait
      ? `Забагато завантажень, спробуйте ${wait}`
      : "Забагато завантажень, спробуйте за кілька хвилин";
  }
  return error.requestId ? `${error.message}. Код помилки: ${error.requestId}` : error.message;
}

function deleteMessage(error: ApiError): string {
  if (error.code === "DOCUMENT_IN_USE") return "Документ використовується в плані, який уже подано";
  if (error.status === 404) return "Документ не знайдено";
  return error.message;
}

export function DeaneryPage({ pollMs, archive = false }: { pollMs?: number; archive?: boolean }) {
  const [params, setParams] = useSearchParams();
  const limits = useConfig().data?.limits;
  const currentYear = new Date().getFullYear() - (new Date().getMonth() < 8 ? 1 : 0);
  const minYear = Math.min(limits?.academic_year_min ?? 2024, currentYear - 3);
  const year = planYearFromParam(params.get("year"), { ...limits, academic_year_min: minYear } as NonNullable<typeof limits>);
  const maxYear = limits?.academic_year_max ?? 2030;
  const years = Array.from({ length: maxYear - minYear + 1 }, (_, index) => minYear + index);

  const upload = useUploadDocument();
  const remove = useDeleteDocument();
  const documentList = useDeaneryDocuments(year);
  const documents = documentList.data?.deanery_documents ?? [];
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadedId, setUploadedId] = useState<number | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [target, setTarget] = useState<DeaneryDocument | null>(null);

  const latestDocument = [...documents].sort(
    (a, b) => b.uploaded_at.localeCompare(a.uploaded_at) || b.id - a.id,
  )[0];
  const activeId = documents.some((doc) => doc.id === selectedId)
    ? selectedId
    : (uploadedId ?? latestDocument?.id ?? null);
  const active = useDeaneryDocument(activeId, { pollMs });
  const uploadResult = useDeaneryDocument(uploadedId === activeId ? null : uploadedId, { pollMs });
  const courses = active.data?.normative_courses?.length ? active.data.normative_courses : null;

  // Повідомлення живе, поки щойно завантажений документ ще розпізнається.
  const latestUpload = uploadedId === activeId ? active : uploadResult;
  const uploaded = latestUpload.data ?? documents.find((doc) => doc.id === uploadedId);
  const recognizing =
    uploadedId !== null && !latestUpload.isError && (!uploaded || uploaded.parse_status === "pending");

  function handleFile(file: File) {
    if (documentList.isPending || documentList.isError) return;
    setUploadError(null);
    setUploadedId(null);
    upload.mutate(
      { file, academicYear: year },
      {
        onSuccess: (doc) => setUploadedId(doc.id),
        onError: (error) => setUploadError(uploadMessage(error)),
      },
    );
  }

  function confirmDelete() {
    if (!target) return;
    remove.mutate(target.id, {
      onSuccess: () => {
        toast.success("Документ видалено");
        if (target.id === uploadedId) setUploadedId(null);
        setTarget(null);
      },
      onError: (error) => {
        setDeleteError(deleteMessage(error));
        setTarget(null);
      },
    });
  }

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-[22px]">
          Документ деканату на {year}/{year + 1}
        </h1>
        <label className="flex items-center gap-2 text-sm">
          Навчальний рік документа
          <select
            className="rounded-lg border border-rule bg-surface px-2 py-1"
            value={year}
            disabled={upload.isPending}
            onChange={(event) => {
              setSelectedId(null);
              setUploadedId(null);
              setUploadError(null);
              const next = new URLSearchParams(params);
              next.set("year", event.target.value);
              setParams(next);
            }}
          >
            {years.map((option) => (
              <option key={option} value={option}>
                {option}/{option + 1}
              </option>
            ))}
          </select>
        </label>
        {!archive && <Link
          to={`/path/create?year=${year}`}
          className="rounded-[10px] px-4 py-2.5 font-semibold text-ink ring-1 ring-inset ring-rule transition-[transform,background-color] duration-150 ease-out hover:bg-surface active:scale-[.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
        >
          Пропустити зараз
        </Link>}
      </div>

      {documentList.isError && (
        <div role="alert">
          <p>Не вдалося завантажити документи</p>
          <button
            type="button"
            onClick={() => {
              void documentList.refetch();
            }}
          >
            Повторити
          </button>
        </div>
      )}
      {documentList.isPending && <p role="status">Завантаження документів…</p>}
      {active.isError && (
        <div role="alert">
          <p>Не вдалося завантажити нормативні дисципліни</p>
          <button
            type="button"
            onClick={() => {
              void active.refetch();
            }}
          >
            Повторити
          </button>
        </div>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-[1fr_320px]">
        <div className="grid gap-4">
          <Card>
            <h2 className="font-display text-base">Завантажте документ</h2>
            <p className="mt-1 mb-4 text-ink-2">
              Додайте файл від деканату з нормативними дисциплінами на цей рік. Так ви не оберете
              те, на що вас уже записали. PDF або DOCX, до 10 МБ.
            </p>
            <Dropzone
              maxBytes={limits?.max_upload_bytes ?? DEFAULT_MAX_BYTES}
              disabled={upload.isPending || documentList.isPending || documentList.isError}
              onFile={handleFile}
              error={uploadError}
            />
            {recognizing && (
              <p role="status" className="mt-3 text-ok">
                Завантажено, розпізнаємо…
              </p>
            )}
          </Card>
          {deleteError && (
            <p role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
              {deleteError}
            </p>
          )}
          {documents.map((doc) => (
            <DocumentCard
              key={doc.id}
              doc={doc}
              selected={doc.id === activeId}
              pollMs={pollMs}
              onSelect={setSelectedId}
              onDelete={(item) => {
                setDeleteError(null);
                setTarget(item);
              }}
            />
          ))}
        </div>
        <NormativePanel courses={courses} year={year} showNext={!archive} />
        {!!active.data?.parse_rows?.length && (
          <section className="grid gap-2">
            <h2 className="font-semibold">Звірка з каталогом САЗ</h2>
            <ul>
              {active.data.parse_rows.map((row, index) => (
                <li key={index}>
                  {row.raw_title || row.raw_row} · {row.component === "elective" ? "Вибіркова" : "Нормативна"}
                  {row.trimester ? ` · Триместр ${row.trimester}` : ""}
                  {row.credits != null ? ` · ${row.credits} ЄКТС` : ""}
                  {row.error ? ` · ${row.error}` : " · Зіставлено із САЗ"}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      <ConfirmDialog
        open={target !== null}
        title="Видалити документ?"
        description={target ? `Файл «${target.original_filename}» буде видалено.` : undefined}
        confirmLabel="Видалити"
        busy={remove.isPending}
        onConfirm={confirmDelete}
        onCancel={() => setTarget(null)}
      />
    </div>
  );
}
