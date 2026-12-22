export default function InviteInvalid() {
  return (
    <>
      <h1>This invite link doesn't work</h1>
      <div className="card">
        <p>It may have been used already, cancelled, or it's more than 14 days old.</p>
        <p>Ask the person who invited you to send a new one. If you already have an account, <a href="/accounts/login/">sign in</a>.</p>
      </div>
    </>
  );
}
