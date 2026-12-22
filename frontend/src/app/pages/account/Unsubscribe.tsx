import { Form } from "@/lib/router";

/** From a link in an email: turn that kind of email off. No sign-in needed. */
export default function Unsubscribe({ done, what }: { done: boolean; what: string }) {
  return (
    <>
      <h1>Unsubscribe</h1>
      <div className="card">
        {done ? (
          <p>Done: you won't get {what} any more. You can turn them back on from your profile.</p>
        ) : (
          <>
            <p>Stop {what}?</p>
            <Form><button type="submit" className="button">Stop {what}</button></Form>
          </>
        )}
      </div>
    </>
  );
}
