/* Blocking someone, asked the same way everywhere: what ends, and what
   doesn't where the two are on a trip together. */
import type { ReactNode } from "react";
import { PostButton } from "@/lib/router";
import "../../styles/group.css";
import { t } from "../../i18n";

/** Where they are together: this trip, this pot, or other trips. */
export type Together = "trip" | "pot" | "trips" | "";

export function blockWords(name: string, together: Together) {
  const words = t("Block {name}? They stop seeing your plans and you stop seeing theirs. You won't see what they write on any trip, and they can't follow or invite you. They aren't told.", { name });
  const stays = {
    trip: t("You both stay on this trip, and what is on it is still seen by everyone there."),
    pot: t("You both stay in this pot, and what is in it is still seen by everyone there."),
    trips: t("You both stay on the trips you share, and what is on them is still seen by everyone there."),
    "": "",
  }[together];
  const lists = t("On a shared list of adventures that one of you owns, the other comes off it and their ideas go with them.");
  return [words, stays, lists].filter(Boolean).join(" ");
}

export function BlockButton({ to, data, name, together, className, children }: {
  to: string; data?: Record<string, string | number>; name: string; together: Together; className?: string; children?: ReactNode;
}) {
  return <PostButton to={to} data={data} className={className} danger confirm={blockWords(name, together)}>{children ?? t("Block")}</PostButton>;
}

/** The "···" beside a person, with what is rarely wanted. */
export function More({ name, children }: { name: string; children: ReactNode }) {
  return (
    <details className="g-menu">
      <summary aria-label={t("More about {name}", { name })}><span aria-hidden="true">···</span></summary>
      <div className="g-menu-list">{children}</div>
    </details>
  );
}
