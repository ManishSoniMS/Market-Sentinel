import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router";
import { More, NotFound } from "./screens/More";
import { Page } from "./shell/Screen";
import { SkeletonBlock } from "./ui/Skeleton";

/* One chunk per screen, so the first load carries only the shell and one screen. */
const Today = lazy(() => import("./screens/Today").then((m) => ({ default: m.Today })));
const Reports = lazy(() => import("./screens/Reports").then((m) => ({ default: m.Reports })));
const Ideas = lazy(() => import("./screens/Ideas").then((m) => ({ default: m.Ideas })));
const Value = lazy(() => import("./screens/Value").then((m) => ({ default: m.Value })));
const Ipos = lazy(() => import("./screens/Ipos").then((m) => ({ default: m.Ipos })));
const Portfolio = lazy(() => import("./screens/Portfolio").then((m) => ({ default: m.Portfolio })));
const Ledger = lazy(() => import("./screens/Ledger").then((m) => ({ default: m.Ledger })));
const Tax = lazy(() => import("./screens/Tax").then((m) => ({ default: m.Tax })));
const International = lazy(() => import("./screens/International").then((m) => ({ default: m.International })));
const Calls = lazy(() => import("./screens/Calls").then((m) => ({ default: m.Calls })));
const Scorecard = lazy(() => import("./screens/Scorecard").then((m) => ({ default: m.Scorecard })));
const Shadow = lazy(() => import("./screens/Shadow").then((m) => ({ default: m.Shadow })));
const Markets = lazy(() => import("./screens/Markets").then((m) => ({ default: m.Markets })));
const Terminal = lazy(() => import("./screens/Terminal").then((m) => ({ default: m.Terminal })));
const Pipeline = lazy(() => import("./screens/Pipeline").then((m) => ({ default: m.Pipeline })));
const Runs = lazy(() => import("./screens/Runs").then((m) => ({ default: m.Runs })));
const Health = lazy(() => import("./screens/Health").then((m) => ({ default: m.Health })));
const Settings = lazy(() => import("./screens/Settings").then((m) => ({ default: m.Settings })));

/* The endpoints each screen is built on. A vitest renders every screen and
   checks it asks for them; tests/run_tests.py checks the server has them. */
export const ENDPOINTS: Record<string, string[]> = {
  "/": ["/api/today"],
  "/reports": ["/api/report/india"],
  "/ideas": ["/api/report/india", "/api/report/us"],
  "/value": ["/api/value"],
  "/ipos": ["/api/ipo"],
  "/portfolio": ["/api/portfolio", "/api/attribution"],
  "/ledger": ["/api/ledger"],
  "/tax": ["/api/tax"],
  "/international": ["/api/intl", "/api/compliance"],
  "/calls": ["/api/calls"],
  "/scorecard": ["/api/scorecard", "/api/attribution"],
  "/shadow": ["/api/shadow"],
  "/markets": ["/api/markets"],
  "/terminal": ["/api/help"],
  "/pipeline": ["/api/pipeline"],
  "/runs": ["/api/jobs", "/api/usage", "/api/logs"],
  "/health": ["/api/health"],
  "/settings": ["/api/config"],
};

export function AppRoutes() {
  return (
    <Suspense fallback={<Page><SkeletonBlock /></Page>}>
      <Routes>
        <Route path="/" element={<Today />} />
        <Route path="/reports/:kind?" element={<Reports />} />
        <Route path="/ideas" element={<Ideas />} />
        <Route path="/value" element={<Value />} />
        <Route path="/ipos" element={<Ipos />} />
        <Route path="/portfolio" element={<Portfolio />} />
        <Route path="/ledger" element={<Ledger />} />
        <Route path="/tax" element={<Tax />} />
        <Route path="/international" element={<International />} />
        <Route path="/calls" element={<Calls />} />
        <Route path="/scorecard" element={<Scorecard />} />
        <Route path="/shadow" element={<Shadow />} />
        <Route path="/markets" element={<Markets />} />
        <Route path="/terminal" element={<Terminal />} />
        <Route path="/pipeline" element={<Pipeline />} />
        <Route path="/runs" element={<Runs />} />
        <Route path="/health" element={<Health />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/more" element={<More />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  );
}
