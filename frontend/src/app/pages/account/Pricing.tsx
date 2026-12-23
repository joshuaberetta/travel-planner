import { useEffect, useRef, useState } from "react";
import { report } from "@/lib/errors";
import { notify, useShared } from "@/lib/router";
import { T, t } from "../../../i18n";

type Period = "monthly" | "yearly";
type Paid = "plus" | "max";
interface Price { id: string; amount: string; per_month: string; saving: number }
interface Props {
  prices: Record<Paid, Record<Period, Price>>;
  plan: "free" | Paid;
  paying: boolean;
  on_sale: Record<Paid, boolean>;
  checkout: Checkout | null;
  credits: (Checkout & { id: string; amount: string }) | null;
  free_follow_limit: number;
}

interface Checkout { token: string; sandbox: boolean; ref: string; email: string }

/* Paddle.js, loaded only when someone can buy. Card details go to Paddle, never to this app. */
interface PaddleApi {
  Environment: { set: (env: string) => void };
  Initialize: (options: { token: string; eventCallback: (e: { name: string }) => void }) => void;
  Checkout: { open: (options: object) => void };
}
declare global { interface Window { Paddle?: PaddleApi } }
let paddle: Promise<PaddleApi> | null = null;
function loadPaddle(): Promise<PaddleApi> {
  paddle ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
    script.onload = () => (window.Paddle ? resolve(window.Paddle) : reject(new Error("Paddle.js loaded without Paddle")));
    script.onerror = () => { paddle = null; reject(new Error("Paddle.js didn't load")); };
    document.head.append(script);
  });
  return paddle;
}

const RANK = { free: 0, plus: 1, max: 2 };

export default function Pricing({ prices, plan, paying, on_sale, checkout, credits, free_follow_limit }: Props) {
  const { site, user } = useShared();
  const [period, setPeriod] = useState<Period>("yearly");
  const [opening, setOpening] = useState(false);
  const ready = useRef(false);

  useEffect(() => { if (checkout || credits) void loadPaddle().catch(() => undefined); }, [checkout, credits]);

  const buy = (price: Price) => open(checkout, price.id, "/billing/?paid=1");
  const open = async (checkout: Checkout | null, priceId: string, after: string) => {
    if (!checkout) return;
    setOpening(true);
    try {
      const api = await loadPaddle();
      if (!ready.current) {
        if (checkout.sandbox) api.Environment.set("sandbox");
        api.Initialize({
          token: checkout.token,
          eventCallback: (e) => { if (e.name === "checkout.completed") location.href = after; },
        });
        ready.current = true;
      }
      api.Checkout.open({
        items: [{ priceId, quantity: 1 }],
        customData: { ref: checkout.ref },
        settings: { successUrl: `${location.origin}${after}` },
        ...(checkout.email ? { customer: { email: checkout.email } } : {}),
      });
    } catch (err) {
      report(err);
      notify(t("The checkout didn't open. Check that nothing is blocking paddle.com, then try again."));
    } finally {
      setOpening(false);
    }
  };

  const action = (name: Paid, label: string) => {
    const price = prices[name][period];
    if (plan === name) return <p className="plan-now"><strong>{t("Your plan.")}</strong>{site.billing && <> <a href="/billing/">{t("Manage")}</a></>}</p>;
    if (RANK[plan] > RANK[name]) return <p className="muted small">{t("Included in your plan.")}</p>;
    if (!site.billing) return <p className="muted small">{t("Included for everyone for now.")}</p>;
    if (!on_sale[name]) return <p className="muted small">{t("Not on sale yet.")}</p>;
    if (paying) return <p><a className="button secondary" href="/billing/"><T text="Change to {label}" label={label} /></a></p>;
    if (!user) {
      return <p className="muted small">{site.signup_open && <><T text="<a>Sign up</a> or" a={<a href="/accounts/signup/" data-native />} />{" "}</>}<T text="<a>sign in</a> to upgrade." a={<a href="/accounts/login/?next=/pricing/" data-native />} /></p>;
    }
    if (!checkout || !price.id) return <p className="muted small">{period === "yearly" ? t("Not on sale yearly yet.") : t("Not on sale monthly yet.")}</p>;
    return <button type="button" className="button" disabled={opening} onClick={() => buy(price)}><T text="Get {label}" label={label} /></button>;
  };

  const cost = (name: Paid) => {
    const p = prices[name][period];
    return (
      <p className="plan-price">
        {p.per_month}<small>{" "}{t("a month")}</small>
        <span className="plan-total">
          {period === "yearly" ? <><T text="{amount} paid once a year" amount={p.amount} />{p.saving > 0 && <em> · {t("{saving}% less", { saving: p.saving })}</em>}</> : t("paid monthly, cancel any time")}
        </span>
      </p>
    );
  };

  return (
    <>
      <div className="pricing-head">
        <div>
          <h1>{t("Plans##subscriptions")}</h1>
          <p className="muted">{t("Your plans are private by default, whichever plan you're on. Downgrading never deletes anything.")}</p>
        </div>
        <div className="segmented" role="group" aria-label={t("Pay")}>
          <button type="button" aria-pressed={period === "monthly"} onClick={() => setPeriod("monthly")}>{t("Monthly")}</button>
          <button type="button" aria-pressed={period === "yearly"} onClick={() => setPeriod("yearly")}>{t("Yearly")}</button>
        </div>
      </div>
      <div className="plans">
        <section className="card plan">
          <h2>{t("Free")}</h2>
          <p className="plan-price">{prices.plus.monthly.amount.replace(/[\d.,]+/, "0")}<span className="plan-total">{t("for good")}</span></p>
          <ul>
            <li>{t("Your stays and events, map, timeline, travel lines and calendar feed")}</li>
            <li>{t("Weigh up undecided plans side by side")}</li>
            <li><T text="Follow up to {free_follow_limit} people, with levels and groups" free_follow_limit={free_follow_limit} /></li>
            <li>{t("Overlap alerts when your plans cross")}</li>
            <li>{t("Join group trips you're invited to")}</li>
            <li>{t("A before-trip to-do list: Schengen days and passport validity")}</li>
            <li>{t("Export or delete your data any time")}</li>
          </ul>
          {plan === "free" && user && site.billing ? <p className="plan-now"><strong>{t("Your plan.")}</strong></p>
            : !user && site.signup_open && <a className="button secondary" href="/accounts/signup/" data-native>{t("Sign up")}</a>}
        </section>
        <section className="card plan highlight">
          <h2>{t("Plus")}</h2>
          {cost("plus")}
          <ul>
            <li>{t("Everything in Free")}</li>
            <li>{t("Follow as many people as you like")}</li>
            <li>{t("Start group trips: a shared route, tasks, budget and feed")}</li>
            <li>{t("Shared costs on your group trips: split them, keep receipts, settle up, export")}</li>
            <li>{t("Trips with bookings, budgets and spending; settle up with friends")}</li>
            <li>{t("The connector for your own AI assistant (MCP): ask about your plans, add them from emails")}</li>
            {site.agent && <li>{t("The research agent, weekly: entry rules, advisories and place briefs for your trips, with sources")}</li>}
            {site.agent && <li>{t("Ideas for your bucket list from a sentence, and research on each adventure: when, what it costs, who to write to")}</li>}
          </ul>
          {action("plus", "Plus")}
        </section>
        <section className="card plan">
          <h2>{t("Max")}</h2>
          {cost("max")}
          <ul>
            <li>{t("Everything in Plus")}</li>
            <li>{t("The research agent checks daily, and on demand when plans change")}</li>
            <li className="soon"><T text="The assistant in the app and in trip chats <span>being built</span>" span={<span className="pill" />} /></li>
            <li className="soon"><T text="A personal guide for each trip: culture, language, history and picks for you <span>being built</span>" span={<span className="pill" />} /></li>
            <li className="soon"><T text="Flight price watching and live alerts <span>being built</span>" span={<span className="pill" />} /></li>
          </ul>
          {action("max", "Max")}
        </section>
      </div>
      {credits && (
        <section className="card" id="more">
          <h2>{t("More research")}</h2>
          <p>{t("Every paid plan includes research by the assistant each month: your upcoming trips, adventures on your bucket list, and ideas. If you use it up before the 1st, a pack of extra research keeps it going. It doesn't expire.")}</p>
          {new URLSearchParams(location.search).get("extra") === "1"
            ? <p><strong>{t("Thank you. The extra research is added within a minute.")}</strong></p>
            : <p><button type="button" className="button secondary" disabled={opening} onClick={() => void open(credits, credits.id, "/pricing/?extra=1#more")}>{t("Buy a pack for {price}", { price: credits.amount })}</button></p>}
        </section>
      )}
      {(checkout || credits) && (
        <p className="muted small">
          <T text="Payments are handled by Paddle, our reseller, who also handles tax and invoices. Cancel any time from <a>your plan</a>." a={<a href="/billing/" />} />
        </p>
      )}
    </>
  );
}
