import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Banner, Card, Field } from "../ui";

export default function Login({
  onSuccess,
  initialError,
}: {
  onSuccess: () => Promise<void>;
  initialError?: string | null;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(initialError ?? null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.login(email.trim(), password);
      if (!result.linked) {
        setError(
          result.detail ??
            "This account is not linked to an employee record. Use the email stored on the employee.",
        );
        return;
      }
      await onSuccess();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <Card title="Smart Roster Management">
        <p className="muted">Sign in to open your employee, client or company view.</p>
        <Banner onClose={() => setError(null)}>{error}</Banner>
        <form onSubmit={(event) => void submit(event)}>
          <Field label="Email">
            <input
              type="email"
              value={email}
              autoComplete="username"
              onChange={(event) => setEmail(event.target.value)}
            />
          </Field>
          <div style={{ height: "0.6rem" }} />
          <Field label="Password">
            <input
              type="password"
              value={password}
              autoComplete="current-password"
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </div>
        </form>
        <p className="muted" style={{ fontSize: "0.8rem", marginTop: "0.9rem" }}>
          The account email must match an employee record in your company.
        </p>
      </Card>
    </div>
  );
}
