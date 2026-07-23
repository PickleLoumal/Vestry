import { HomeLayout } from "fumadocs-ui/layouts/home";
import { Link } from "react-router";
import { baseOptions } from "@/lib/layout.shared";

export function meta() {
  return [
    { title: "Vestry Docs" },
    {
      name: "description",
      content:
        "Learn how to use your ledger, Vestry Intelligence, and automations.",
    },
  ];
}

export default function Home() {
  return (
    <HomeLayout {...baseOptions()}>
      <main className="vestry-home">
        <div className="vestry-home-kicker">VESTRY DOCUMENTATION</div>
        <h1>Run your financial life with a ledger you can trust.</h1>
        <p>
          Understand Vestry, record your finances, use financial intelligence,
          and automate the work you repeat.
        </p>
        <div className="vestry-home-actions">
          <Link
            className="vestry-primary-button"
            to="/docs/getting-started/welcome"
          >
            Get started
          </Link>
          <Link className="vestry-secondary-button" to="/docs">
            Browse all guides
          </Link>
        </div>
      </main>
    </HomeLayout>
  );
}
