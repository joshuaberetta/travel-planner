import { useShared } from "@/lib/router";

export default function Welcome() {
  const { site } = useShared();
  return (
    <div className="narrow">
      <h1>Welcome to {site.name}</h1>
      <p>Three things to get going. Everything is private until you choose otherwise.</p>
      <ol className="steps">
        <li><a href="/profile/">Your name, colour and home base</a>, so stays near home don't count as trips.</li>
        <li><a href="/stays/new/">Add your first stay</a>: where you'll be and when. Rough dates are fine.</li>
        <li><a href="/people/">Follow a friend</a>, or invite one. You'll hear when your plans cross.</li>
      </ol>
      <p className="muted small">Two-factor login is on your <a href="/profile/">profile</a>.</p>
      <p><a className="button" href="/">Go to my timeline</a></p>
    </div>
  );
}
