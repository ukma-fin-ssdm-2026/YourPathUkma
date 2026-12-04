// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: dnd.test.tsx.
// Перетягування дисципліни з каталогу у власну колонку. Запасний шлях для клавіатури й телефону кнопка «+».
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  pointerWithin,
  rectIntersection,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { GripVertical } from "lucide-react";
import { createContext, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Discipline } from "../../api/types";
import { creditsWord, formatCredits } from "../../lib/credits";
import { trimesterLabel, type Trimester } from "../../lib/trimester";
import { dropVerdict } from "./plan";

export type DropDecision =
  | { kind: "add"; discipline: Discipline; trimester: Trimester }
  | { kind: "reject"; message: string }
  | { kind: "ignore" };

export function decideDrop(
  discipline: Discipline | null,
  trimester: Trimester | null,
): DropDecision {
  if (!discipline || trimester === null) return { kind: "ignore" };
  const verdict = dropVerdict(discipline, trimester);
  return verdict.ok
    ? { kind: "add", discipline, trimester }
    : { kind: "reject", message: verdict.message };
}

/** Як виглядає колонка під час перетягування: підсвічена, якщо підходить, або з поясненням, якщо ні. */
export function columnState(
  active: Discipline | null,
  column: Trimester,
  isOver: boolean,
): { over: boolean; hint: string | null } {
  if (!active || !isOver) return { over: false, hint: null };
  const verdict = dropVerdict(active, column);
  return verdict.ok ? { over: true, hint: null } : { over: false, hint: verdict.message };
}

/**
 * Колонка визначається за вказівником: хендл стоїть на краю широкої картки, і за площею перетину
 * картка «потрапляла» б у сусідню колонку. Без вказівника (клавіатура) лишається площа перетину.
 */
export const pointerFirst: CollisionDetection = (args) => {
  const underPointer = pointerWithin(args);
  return underPointer.length > 0 ? underPointer : rectIntersection(args);
};

export function makeDragHandlers(deps: {
  setActive: (discipline: Discipline | null) => void;
  setMessage: (message: string | null) => void;
  onDropDiscipline: (discipline: Discipline, trimester: Trimester) => void;
}) {
  return {
    onDragStart(event: DragStartEvent) {
      deps.setMessage(null);
      deps.setActive((event.active.data.current?.discipline as Discipline | undefined) ?? null);
    },
    onDragEnd(event: DragEndEvent) {
      const discipline = (event.active.data.current?.discipline as Discipline | undefined) ?? null;
      const trimester = (event.over?.data.current?.trimester as Trimester | undefined) ?? null;
      deps.setActive(null);
      const decision = decideDrop(discipline, trimester);
      if (decision.kind === "add") deps.onDropDiscipline(decision.discipline, decision.trimester);
      if (decision.kind === "reject") deps.setMessage(decision.message);
    },
    onDragCancel() {
      deps.setActive(null);
    },
  };
}

const ActiveContext = createContext<Discipline | null>(null);
export const useActiveDiscipline = () => useContext(ActiveContext);

/**
 * Картка, яка «летить» за вказівником. Малюється в DragOverlay у body, поверх усього:
 * власна картка в каталозі лежить у контейнері з прокруткою (overflow) і там обрізалась би.
 */
function DragPreview({ discipline }: { discipline: Discipline }) {
  return (
    <div className="rotate-[1.5deg] cursor-grabbing rounded-[10px] bg-surface px-3.5 py-2.5 shadow-xl ring-2 ring-cobalt">
      <b className="block break-words font-semibold">{discipline.title}</b>
      <small className="block text-ink-2">
        {trimesterLabel(discipline.trimester as Trimester)} · {formatCredits(discipline.credits)}{" "}
        {creditsWord(discipline.credits)}
      </small>
    </div>
  );
}

export function BuilderDnd({
  onDropDiscipline,
  children,
}: {
  onDropDiscipline: (discipline: Discipline, trimester: Trimester) => void;
  children: ReactNode;
}) {
  const [active, setActive] = useState<Discipline | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );
  const handlers = makeDragHandlers({ setActive, setMessage, onDropDiscipline });
  return (
    <DndContext sensors={sensors} collisionDetection={pointerFirst} {...handlers}>
      <ActiveContext.Provider value={active}>
        {message && (
          <p role="status" className="mb-3 rounded-[10px] bg-warn-bg px-4 py-2.5 text-warn">
            {message}
          </p>
        )}
        {children}
        {createPortal(
          <DragOverlay zIndex={60}>
            {active ? <DragPreview discipline={active} /> : null}
          </DragOverlay>,
          document.body,
        )}
      </ActiveContext.Provider>
    </DndContext>
  );
}

export function DraggableRow({
  discipline,
  disabled = false,
  children,
}: {
  discipline: Discipline;
  disabled?: boolean;
  children: ReactNode;
}) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `discipline-${discipline.id}-${discipline.trimester}`,
    data: { discipline },
    disabled,
  });
  return (
    <div
      ref={setNodeRef}
      className={"rise transition-opacity duration-150 " + (isDragging ? "opacity-40" : "")}
    >
      <div className="flex items-stretch gap-1">
        <button
          type="button"
          aria-label={`Перетягнути ${discipline.title}`}
          disabled={disabled}
          {...attributes}
          {...listeners}
          className="grid cursor-grab touch-none place-items-center rounded-md px-0.5 text-ink-2 transition-colors hover:text-ink focus-visible:outline-2 focus-visible:outline-cobalt disabled:cursor-not-allowed disabled:opacity-40"
        >
          <GripVertical aria-hidden="true" className="size-4" strokeWidth={1.75} />
        </button>
        <div className="min-w-0 flex-1">{children}</div>
      </div>
    </div>
  );
}

export function DroppableColumn({
  trimester,
  children,
}: {
  trimester: Trimester;
  children: (hint: string | null) => ReactNode;
}) {
  const active = useActiveDiscipline();
  const { setNodeRef, isOver } = useDroppable({ id: `column-${trimester}`, data: { trimester } });
  const { over, hint } = columnState(active, trimester, isOver);
  const compatible = active !== null && active.trimester === trimester;
  return (
    <div
      ref={setNodeRef}
      data-over={over}
      className={
        "rounded-2xl transition-[box-shadow,scale] duration-200 ease-out " +
        (over
          ? "scale-[1.01] ring-2 ring-cobalt"
          : compatible
            ? "ring-1 ring-cobalt/40"
            : "")
      }
    >
      {children(hint)}
    </div>
  );
}
