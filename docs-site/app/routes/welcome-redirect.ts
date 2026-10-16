import { redirect } from "react-router";

export function loader() {
  return redirect("/docs");
}

export default function WelcomeRedirect() {
  return null;
}
