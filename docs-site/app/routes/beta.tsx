import { Link } from "react-router";

export function meta() {
  return [
    { title: "Invitation only — Vestry" },
    {
      name: "description",
      content: "Vestry beta access is currently invitation only.",
    },
  ];
}

export default function Beta() {
  return (
    <main className="vestry-beta-page">
      <div className="vestry-beta-layout">
        <section className="vestry-beta-message" aria-labelledby="beta-title">
          <h1 id="beta-title">Invitation only</h1>
          <p className="vestry-beta-copy">
            Vestry is currently available to invited beta members.
          </p>
          <Link className="vestry-beta-back" to="/docs">
            Back to documentation
            <span aria-hidden>→</span>
          </Link>
        </section>

        <figure className="vestry-beta-visual">
          <img
            src="/images/vestry-beta.png"
            alt="Vestry financial intelligence workspace"
          />
        </figure>
      </div>
    </main>
  );
}
