import { Bug, FileText, Image, Play, ShieldCheck, Sparkles } from "lucide-react";
import { Link } from "react-router";
import { Logo } from "@/components/AppShell";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useDocumentTitle } from "@/lib/hooks";

const FEATURES = [
  { icon: FileText, title: "Requirements to test cases", text: "Write a user story or acceptance criteria and get positive, negative, boundary and validation cases to review." },
  { icon: Sparkles, title: "AI that stays honest", text: "AI drafts are editable and never run until a person approves them. Nothing is marked as passed before it runs." },
  { icon: Play, title: "Real browser runs", text: "Tests run in headless Chromium in an isolated runner with time limits, memory limits and a strict network policy." },
  { icon: Image, title: "Evidence on failure", text: "Each failure keeps the failed step, error, console output and screenshots, so you can see what happened." },
  { icon: Bug, title: "Bug reports in one click", text: "Turn a failure into a bug report with steps, environment and logs. Export it as Markdown or PDF." },
  { icon: ShieldCheck, title: "Only sites you own", text: "A site must prove it authorised your workspace before TestPilot will open it. Internal addresses are blocked." },
];

export default function Landing() {
  useDocumentTitle("");
  const { status } = useAuth();
  return (
    <div className="min-h-screen bg-background">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <Logo />
        <div className="flex gap-2">
          {status === "authenticated" ? (
            <Button asChild>
              <Link to="/app">Open app</Link>
            </Button>
          ) : (
            <>
              <Button variant="ghost" asChild>
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild>
                <Link to="/register">Create account</Link>
              </Button>
            </>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 pb-20">
        <section className="py-16 text-center sm:py-24">
          <h1 className="mx-auto max-w-3xl text-4xl font-semibold tracking-tight text-foreground sm:text-5xl">
            From requirement to tested, with the evidence to prove it
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-muted-foreground">
            TestPilot AI writes test cases from your requirements, runs them in a real browser, and turns failures into bug reports. Results come from
            the run, never from a guess.
          </p>
          <div className="mt-8 flex justify-center gap-3">
            <Button size="lg" asChild>
              <Link to={status === "authenticated" ? "/app/projects" : "/register"}>Try it with the Demo Shop</Link>
            </Button>
          </div>
        </section>
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <div key={title} className="rounded-xl border border-border bg-card p-5">
              <Icon className="size-5 text-accent" aria-hidden />
              <h2 className="mt-3 font-semibold text-foreground">{title}</h2>
              <p className="mt-1 text-sm text-muted-foreground">{text}</p>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}
