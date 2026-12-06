// Використання ШІ: Codex виправив #220; перевірка: регресії Vitest, ESLint і TypeScript.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: upload.test.tsx, documents.test.tsx.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
// Використання ШІ: Codex змінив компонування архіву. Перевірка: Vitest і TypeScript.
// Використання ШІ: Codex обмежив вибір в архіві завершеними роками бакалаврату. Перевірка: upload.test.tsx.
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useConfig } from "../../api/config";
import { ApiError, formatRetryAfter } from "../../api/errors";
import type { DeaneryDocument } from "../../api/types";
import { Card } from "../../ui/Card";
import { Badge } from "../../ui/Badge";
import { formatCredits } from "../../lib/credits";
import { trimesterLabel } from "../../lib/trimester";
import { ConfirmDialog } from "../plans/ConfirmDialog";
import { planYearFromParam } from "../../lib/planParams";
import { useMe } from "../profile/useMe";
import { DocumentCard } from "./DocumentCard";
import { Dropzone } from "./Dropzone";
import { NormativePanel } from "./NormativePanel";
import {
  useDeaneryDocument,
  useDeaneryDocuments,
  useDeleteDocument,
  useResolveDocumentRow,
  useUploadDocument,
} from "./useDeanery";

const DEFAULT_MAX_BYTES = 10_485_760;

function uploadMessage(error: ApiError): string {
  if (error.code === "DOCUMENT_ALREADY_EXISTS") return "Спершу видаліть документ за цей рік.";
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
  return archive ? <DeaneryArchive pollMs={pollMs} /> : <DeaneryDocumentsPage pollMs={pollMs} />;
}

function DeaneryArchive({ pollMs }: { pollMs?: number }) {
  const profile = useMe();
  const courseYear = profile.data?.student?.course_year;
  const today = new Date();
  const currentYear = today.getFullYear() - Number(today.getMonth() < 8);

  if (courseYear && courseYear > 1 && courseYear <= 4) {
    return <DeaneryDocumentsPage pollMs={pollMs} archiveYears={{ min: currentYear - courseYear + 1, max: currentYear - 1 }} />;
  }

  return (
    <Card className="grid gap-3 p-6">
      <h1 className="font-display text-[22px]">Документи деканату</h1>
      {profile.isPending && <p role="status">Завантажуємо навчальні роки…</p>}
      {profile.isError && <p role="alert">Не вдалося завантажити дані профілю.</p>}
      {profile.isSuccess && <p>{courseYear === 1
        ? "У вас ще немає завершених навчальних років."
        : "Архів доступний для студентів бакалаврату після завершення першого курсу."}</p>}
    </Card>
  );
}

function DeaneryDocumentsPage({ pollMs, archiveYears }: { pollMs?: number; archiveYears?: { min: number; max: number } }) {
  const archive = archiveYears !== undefined;
  const [params, setParams] = useSearchParams();
  const limits = useConfig().data?.limits;
  const currentYear = new Date().getFullYear() - (new Date().getMonth() < 8 ? 1 : 0);
  const minYear = archiveYears?.min ?? Math.min(limits?.academic_year_min ?? 2024, currentYear - 3);
  const maxYear = archiveYears?.max ?? limits?.academic_year_max ?? 2030;
  const year = planYearFromParam(params.get("year"), {
    ...limits, academic_year_min: minYear, academic_year_max: maxYear,
  } as NonNullable<typeof limits>);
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
    if (documentList.isPending || documentList.isError || documents.length) return;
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
      <div className={`grid items-start gap-5 ${archive ? "grid-cols-[minmax(0,1fr)]" : "lg:grid-cols-[1fr_320px]"}`}>
        <div className={archive ? "contents" : "grid gap-4"}>
          <Card>
            <h2 className="font-display text-base">
              {documents.length ? "Документ за рік" : "Завантажте документ"}
            </h2>
            {documents.length > 0 ? (
              <p className="mt-1 text-sm text-ink-2">Щоб замінити файл, спершу видаліть поточний документ.</p>
            ) : (
              <>
                <p className="mt-1 mb-4 text-ink-2">PDF або DOCX за вибраний навчальний рік, до 10 МБ.</p>
                <Dropzone
                  maxBytes={limits?.max_upload_bytes ?? DEFAULT_MAX_BYTES}
                  disabled={upload.isPending || documentList.isPending || documentList.isError}
                  onFile={handleFile}
                  error={uploadError}
                />
              </>
            )}
            {recognizing && (
              <p role="status" className="mt-3 text-ok">
                Завантажено, розпізнаємо…
              </p>
            )}
          </Card>
          <div className="grid min-w-0 gap-3">
            {archive && <h2 className="font-display text-base">Завантажені документи</h2>}
            {archive && documentList.isSuccess && documents.length === 0 && (
              <p className="rounded-2xl border border-dashed border-rule p-4 text-sm text-ink-2">
                За цей рік ще немає документів.
              </p>
            )}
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
        </div>
        <div className="min-w-0">
          {active.data?.parse_rows?.length ? (
            <Reconciliation documentId={active.data.id} rows={active.data.parse_rows} />
          ) : (
            (!archive || courses) && <NormativePanel courses={courses} year={year} showNext={!archive} />
          )}
        </div>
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


function Reconciliation({
  documentId, rows,
}: { documentId: number; rows: NonNullable<DeaneryDocument["parse_rows"]> }) {
  const resolve = useResolveDocumentRow(documentId);
  const isMatched = (row: (typeof rows)[number]) => row.course_id != null && !row.error;
  const matched = rows.filter(isMatched).length;
  return (
    <section aria-labelledby="reconciliation-heading" className="min-w-0 overflow-hidden rounded-2xl border border-rule bg-surface">
      <div className="grid gap-2 border-b border-rule p-4">
        <h2 id="reconciliation-heading" className="font-display text-base">Звірка з каталогом САЗ</h2>
        <div className="flex flex-wrap gap-2">
          <Badge tone="ok">Зіставлено {matched} із {rows.length}</Badge>
          {matched < rows.length && <Badge tone="warn">Потребують перевірки: {rows.length - matched}</Badge>}
        </div>
      </div>
      {resolve.error && <p role="alert" className="px-4 py-2 text-sm text-bad">{resolve.error.message}</p>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[470px] border-collapse text-left text-sm">
          <caption className="sr-only">Результати звірки рядків документа</caption>
          <thead className="bg-paper text-ink-2">
            <tr>
              <th scope="col" className="px-4 py-2">Дисципліна</th>
              <th scope="col" className="px-3 py-2">Триместр</th>
              <th scope="col" className="px-3 py-2 text-right">ЄКТС</th>
              <th scope="col" className="px-4 py-2">Результат</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {rows.map((row, index) => (
              <tr key={index} className="align-top">
                <th scope="row" className="break-words px-4 py-3 font-medium">
                  {row.raw_title || row.raw_row}
                  {row.raw_title && (
                    <small className="block font-normal text-ink-2">
                      {row.component === "elective" ? "Вибіркова" : "Нормативна"}
                    </small>
                  )}
                </th>
                <td className="px-3 py-3">
                  {row.trimester === 1 || row.trimester === 2 || row.trimester === 3
                    ? trimesterLabel(row.trimester)
                    : "—"}
                </td>
                <td className="px-3 py-3 text-right tabular-nums">
                  {row.credits == null ? "—" : formatCredits(row.credits)}
                </td>
                <td className="px-4 py-3">
                  <Badge tone={isMatched(row) ? "ok" : "warn"}>{isMatched(row) ? "Зіставлено" : "Без збігу"}</Badge>
                  {row.error && <small className="mt-1 block text-ink-2">{row.error}</small>}
                  {row.warning && row.catalog_credits != null && (
                    <small className="mt-1 block text-warn">У документі: {formatCredits(row.credits ?? 0)} ЄКТС.
                      У каталозі: {formatCredits(row.catalog_credits)} ЄКТС.</small>
                  )}
                  {!!row.candidates && row.candidates.length > 1 && (
                    <select
                      aria-label={`Обрати дисципліну: ${row.raw_title}, триместр ${row.trimester}`}
                      className="mt-2 block h-9 w-48 max-w-full truncate rounded-lg border border-rule bg-surface px-2 text-sm"
                      disabled={resolve.isPending}
                      value={row.course_id ?? ""}
                      onChange={(event) => resolve.mutate({ index, courseId: Number(event.target.value) })}
                    >
                      <option value="" disabled>Обрати дисципліну</option>
                      {row.candidates.map((candidate) => (
                        <option key={candidate.course_id} value={candidate.course_id}>
                          {candidate.title} · {candidate.saz_code} · {formatCredits(candidate.credits)} ЄКТС
                          {candidate.instructors.length ? ` · ${candidate.instructors.join(", ")}` : ""}
                        </option>
                      ))}
                    </select>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
