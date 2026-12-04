// Використання ШІ: файл створено за допомогою Antigravity (Google DeepMind). Перевірка: npm run typecheck, lint.
export function SkeletonBlock({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`shimmer rounded-xl bg-rule ${className}`} />;
}

export function ProfileSkeleton() {
  return (
    <div role="status" aria-label="Завантаження профілю…" className="grid gap-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="grid gap-2">
          <SkeletonBlock className="h-9 w-72 max-w-full" />
          <SkeletonBlock className="h-5 w-48" />
        </div>
        <SkeletonBlock className="h-10 w-44 rounded-[10px]" />
      </div>
      <div className="rounded-2xl border border-rule bg-surface p-7">
        <SkeletonBlock className="mb-5 h-6 w-52" />
        <div className="grid gap-6 sm:grid-cols-3">
          <SkeletonBlock className="h-16" />
          <SkeletonBlock className="h-16" />
          <SkeletonBlock className="h-16" />
        </div>
        <SkeletonBlock className="mt-7 h-40" />
      </div>
    </div>
  );
}

export function BuilderSkeleton() {
  return (
    <div role="status" aria-label="Завантаження конструктора…" className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SkeletonBlock className="h-8 w-56" />
        <div className="flex gap-2">
          <SkeletonBlock className="h-10 w-36 rounded-[10px]" />
          <SkeletonBlock className="h-10 w-32 rounded-[10px]" />
        </div>
      </div>
      <SkeletonBlock className="h-24 rounded-2xl" />
      <SkeletonBlock className="h-24 rounded-2xl" />
      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <div className="grid gap-3 md:grid-cols-3">
          <SkeletonBlock className="h-80 rounded-2xl" />
          <SkeletonBlock className="h-80 rounded-2xl" />
          <SkeletonBlock className="h-80 rounded-2xl" />
        </div>
        <SkeletonBlock className="h-96 rounded-2xl" />
      </div>
    </div>
  );
}

export function TableSkeleton() {
  return (
    <div
      role="status"
      aria-label="Завантажуємо плани"
      className="grid gap-2 rounded-2xl border border-rule bg-surface p-4"
    >
      <SkeletonBlock className="h-9" />
      <SkeletonBlock className="h-14" />
      <SkeletonBlock className="h-14" />
      <SkeletonBlock className="h-14" />
    </div>
  );
}

export function CardsSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div role="status" aria-label="Завантаження…" className="grid gap-3 sm:grid-cols-2">
      {Array.from({ length: count }, (_, index) => (
        <SkeletonBlock key={index} className="h-36 rounded-2xl" />
      ))}
    </div>
  );
}

export function FormSkeleton() {
  return (
    <div role="status" aria-label="Завантаження…" className="grid gap-4">
      <SkeletonBlock className="h-32 rounded-2xl" />
      <SkeletonBlock className="h-44 rounded-2xl" />
      <SkeletonBlock className="h-40 rounded-2xl" />
    </div>
  );
}
