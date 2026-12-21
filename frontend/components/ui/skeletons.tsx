import { Card, Skeleton } from "@heroui/react";

/*
 * Placeholders shown by the loading.tsx files while the server renders a
 * page. They mirror each page's layout so the content lands where the
 * skeleton was, without the page jumping.
 */

function Line({ className }: { className: string }) {
  return <Skeleton className={`rounded-md ${className}`} />;
}

export function ProjectGridSkeleton() {
  return (
    <div className="flex flex-col gap-5" aria-busy="true">
      <div className="flex flex-wrap gap-3">
        <Line className="h-10 min-w-64 flex-1" />
        <Line className="h-10 w-48" />
        <Line className="h-10 w-40" />
      </div>
      <Line className="h-8 w-96 max-w-full" />
      <Line className="h-4 w-24" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {Array.from({ length: 8 }, (_, i) => (
          <Card key={i} className="overflow-hidden p-0">
            <Skeleton className="aspect-[4/3] w-full" />
            <Card.Content className="flex flex-col gap-2 p-3">
              <Line className="h-3 w-1/3" />
              <Line className="h-4 w-3/4" />
              <Line className="h-3 w-full" />
              <Line className="h-3 w-2/3" />
            </Card.Content>
          </Card>
        ))}
      </div>
    </div>
  );
}

export function ProjectDetailSkeleton() {
  return (
    <div className="flex flex-col gap-6" aria-busy="true">
      <div className="flex flex-col gap-2">
        <Line className="h-4 w-48" />
        <Line className="h-7 w-80 max-w-full" />
        <Line className="h-4 w-full max-w-3xl" />
        <div className="flex gap-1">
          <Line className="h-6 w-20" />
          <Line className="h-6 w-24" />
          <Line className="h-6 w-16" />
        </div>
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="flex min-w-0 flex-col gap-6">
          <Skeleton className="h-48 w-72 rounded-lg" />
          <Card>
            <Card.Content className="flex flex-col gap-3">
              <Line className="h-5 w-24" />
              {["w-full", "w-11/12", "w-full", "w-4/5", "w-full", "w-2/3", "w-full", "w-5/6"].map(
                (w, i) => (
                  <Line key={i} className={`h-3 ${w}`} />
                ),
              )}
            </Card.Content>
          </Card>
        </div>
        <div className="flex flex-col gap-6">
          <Card>
            <Card.Content className="flex flex-col gap-2">
              <Line className="h-5 w-20" />
              {Array.from({ length: 4 }, (_, i) => (
                <Line key={i} className="h-3 w-full" />
              ))}
            </Card.Content>
          </Card>
          <Card>
            <Card.Content className="flex flex-col gap-2">
              <Line className="h-5 w-20" />
              {Array.from({ length: 5 }, (_, i) => (
                <Line key={i} className="h-6 w-full" />
              ))}
            </Card.Content>
          </Card>
        </div>
      </div>
    </div>
  );
}

/** Administration pages: two columns of cards. */
export function CardsSkeleton() {
  return (
    <div className="grid gap-6 lg:grid-cols-2" aria-busy="true">
      {[0, 1].map((col) => (
        <Card key={col}>
          <Card.Content className="flex flex-col gap-3">
            <Line className="h-5 w-40" />
            <Line className="h-3 w-full" />
            <Line className="h-3 w-3/4" />
            <Line className="h-10 w-full" />
            <Line className="h-10 w-full" />
          </Card.Content>
        </Card>
      ))}
    </div>
  );
}
