import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AppWindow,
  ArrowRight,
  BookOpen,
  Boxes,
  Building2,
  CalendarCheck,
  CheckCircle2,
  Clock,
  Cpu,
  FileText,
  FolderGit2,
  Layers,
  Menu,
  Network,
  ShieldCheck,
  Sparkles,
  Target,
  Users,
  X,
} from 'lucide-react';

interface LandingPageProps {
  isAuthenticated?: boolean;
}

const NAV_LINKS = [
  { href: '#features', label: 'Features' },
  { href: '#workflow', label: 'Workflow' },
  { href: '#research', label: 'Research' },
] as const;

const WORKFLOW_STAGES = [
  {
    title: 'Requirements Engineering',
    icon: FileText,
    artifact: 'Structured, reviewable requirements',
    description:
      'Capture high-level needs, generate structured requirements, and review or approve them before moving forward.',
  },
  {
    title: 'Architecture Design',
    icon: Layers,
    artifact: 'Components, entities and interfaces',
    description:
      'Translate approved requirements into components, data entities, API surfaces and architectural decisions.',
  },
  {
    title: 'Project Planning',
    icon: CalendarCheck,
    artifact: 'Phases, milestones and tasks',
    description:
      'Break scope into phases, milestones, tasks and dependencies with traceability back to requirements and architecture.',
  },
  {
    title: 'Application Generation',
    icon: AppWindow,
    artifact: 'Scaffolded modules and artifacts',
    description:
      'Use plans and templates to generate application modules and artifacts for inspection and review.',
  },
] as const;

const PROBLEMS = [
  {
    icon: Clock,
    title: 'Complex and evolving requirements',
    description:
      'Response workflows vary by region, hazard and agency, and requirements change as situations develop.',
  },
  {
    icon: Layers,
    title: 'Architecture and planning effort',
    description:
      'Designing data models, interfaces and delivery plans adds significant lead time before implementation begins.',
  },
  {
    icon: Network,
    title: 'Coordination across engineering stages',
    description:
      'Requirements, architecture, plans and code must remain aligned as a project evolves.',
  },
  {
    icon: ShieldCheck,
    title: 'Traceability and human review',
    description:
      'Critical systems need review checkpoints and clear links between requirements, design decisions and generated artifacts.',
  },
] as const;

const CAPABILITIES = [
  {
    icon: Cpu,
    title: 'Specialized AI agents',
    description:
      'Role-based agents support requirement analysis, architecture, planning and generation.',
  },
  {
    icon: Building2,
    title: 'Organization & project workspaces',
    description: 'Multi-tenant organizations contain projects with their own members and roles.',
  },
  {
    icon: FileText,
    title: 'Requirements workspace',
    description: 'Create, edit, review and approve structured requirements with provenance tracking.',
  },
  {
    icon: Layers,
    title: 'Architecture workspace',
    description: 'Inspect components, entities, APIs and decisions derived from approved requirements.',
  },
  {
    icon: CalendarCheck,
    title: 'Project planning',
    description:
      'Organize phases, milestones, tasks and dependencies with requirement and architecture traceability.',
  },
  {
    icon: Users,
    title: 'Human approval workflows',
    description:
      'Draft artifacts can be reviewed, approved or rejected by authorized workspace members.',
  },
  {
    icon: Network,
    title: 'Artifact traceability',
    description: 'Link requirements to use cases, stories, architecture elements and planning tasks.',
  },
  {
    icon: Boxes,
    title: 'Application generation',
    description:
      'Generate application scaffolds, then inspect modules, artifacts and generation history.',
  },
] as const;

const RESEARCH_QUESTIONS = [
  'Can AI-assisted requirement analysis reduce software development planning time?',
  'Can AI-assisted project scaffolding reduce initial development effort?',
  'How complete and accurate are AI-generated software engineering artifacts?',
  'Can disaster-specific templates improve rapid application development?',
] as const;

const FLOODSHIELD_PLANNED_SCOPE = [
  'Real-time flood monitoring dashboards',
  'Interactive evacuation mapping with GIS integrations',
  'Citizen SOS reporting and shelter locator interfaces',
  'Municipal alert broadcast status',
] as const;

const PRIMARY_CTA_CLASS =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500';

const SECONDARY_CTA_CLASS =
  'inline-flex items-center justify-center gap-2 rounded-lg border border-[#1e293b] bg-[#0c101f] px-5 py-2.5 text-sm font-semibold text-slate-200 transition-colors hover:border-slate-700 hover:bg-slate-800/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500';

function SectionHeading({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description?: string;
}) {
  return (
    <div className="max-w-3xl">
      <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-blue-400">{eyebrow}</p>
      <h2 className="mt-3 text-2xl font-bold leading-tight text-white sm:text-3xl">{title}</h2>
      {description && (
        <p className="mt-3 text-sm leading-relaxed text-slate-400 sm:text-base">{description}</p>
      )}
    </div>
  );
}

function AuthActions({ isAuthenticated }: { isAuthenticated: boolean }) {
  if (isAuthenticated) {
    return (
      <Link to="/dashboard" className={PRIMARY_CTA_CLASS}>
        <span>Go to Dashboard</span>
        <ArrowRight className="h-4 w-4" />
      </Link>
    );
  }

  return (
    <>
      <Link to="/login" className={SECONDARY_CTA_CLASS}>
        <span>Sign in</span>
      </Link>
      <Link to="/register" className={PRIMARY_CTA_CLASS}>
        <span>Get started</span>
        <ArrowRight className="h-4 w-4" />
      </Link>
    </>
  );
}

function WorkflowPreview() {
  return (
    <div className="rounded-2xl border border-[#1e293b] bg-[#0c101f] p-5 shadow-2xl shadow-black/30">
      <div className="flex items-center justify-between gap-3 border-b border-slate-800 pb-3">
        <span className="text-xs font-semibold text-slate-300">Engineering Pipeline</span>
        <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] font-mono uppercase tracking-wider text-slate-400">
          Structured artifacts
        </span>
      </div>
      <ol className="mt-4 space-y-2.5">
        {WORKFLOW_STAGES.map((stage, index) => {
          const Icon = stage.icon;
          return (
            <li
              key={stage.title}
              className="flex items-center gap-3 rounded-lg border border-slate-800 bg-[#070a13] px-3 py-3"
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-blue-500/25 bg-blue-600/10 text-blue-400">
                <Icon className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-xs font-semibold text-white">{stage.title}</p>
                <p className="truncate text-[10px] text-slate-500">{stage.artifact}</p>
              </div>
              <span className="shrink-0 rounded border border-slate-700 bg-slate-800/60 px-1.5 py-0.5 text-[9px] font-mono uppercase text-slate-400">
                Stage {index + 1}
              </span>
            </li>
          );
        })}
      </ol>
      <div className="mt-4 flex items-start gap-2 rounded-lg border border-emerald-900/30 bg-emerald-950/20 px-3 py-2 text-[10px] leading-relaxed text-emerald-300">
        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>Human review and traceable artifacts across every stage</span>
      </div>
    </div>
  );
}

export default function LandingPage({ isAuthenticated = false }: LandingPageProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="min-h-screen bg-[#070a13] text-[#f3f4f6]">
      {/* =============================================================== */}
      {/* PUBLIC HEADER */}
      {/* =============================================================== */}
      <header className="sticky top-0 z-40 border-b border-[#1e293b] bg-[#070a13]/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <Link
            to="/"
            className="flex items-center gap-3 rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500"
            onClick={() => setMenuOpen(false)}
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-blue-500/30 bg-blue-600/15 text-blue-400">
              <ShieldCheck className="h-5 w-5" />
            </span>
            <span className="flex flex-col leading-tight">
              <span className="text-base font-bold tracking-wide text-white">DisasterForge</span>
              <span className="text-[10px] font-mono text-slate-500">
                AI-Assisted Software Engineering
              </span>
            </span>
          </Link>

          <nav aria-label="Primary" className="hidden items-center gap-7 md:flex">
            {NAV_LINKS.map((link) => (
              <a
                key={link.href}
                href={link.href}
                className="text-sm text-slate-400 transition-colors hover:text-white"
              >
                {link.label}
              </a>
            ))}
          </nav>

          <div className="hidden items-center gap-3 md:flex">
            <AuthActions isAuthenticated={isAuthenticated} />
          </div>

          <button
            type="button"
            className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-[#1e293b] bg-[#0c101f] text-slate-300 transition-colors hover:bg-slate-800/60 md:hidden"
            aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>

        {menuOpen && (
          <div className="border-t border-[#1e293b] bg-[#0c101f] md:hidden">
            <nav aria-label="Mobile" className="mx-auto flex max-w-6xl flex-col gap-1 px-4 py-4 sm:px-6">
              {NAV_LINKS.map((link) => (
                <a
                  key={link.href}
                  href={link.href}
                  className="rounded-lg px-3 py-2 text-sm text-slate-300 transition-colors hover:bg-slate-800/60 hover:text-white"
                  onClick={() => setMenuOpen(false)}
                >
                  {link.label}
                </a>
              ))}
              <div className="mt-3 flex flex-col gap-2 border-t border-slate-800 pt-3">
                <AuthActions isAuthenticated={isAuthenticated} />
              </div>
            </nav>
          </div>
        )}
      </header>

      <main>
        {/* ============================================================= */}
        {/* HERO */}
        {/* ============================================================= */}
        <section className="border-b border-[#1e293b]">
          <div className="mx-auto grid max-w-6xl gap-12 px-4 py-16 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,420px)] lg:items-center lg:gap-16 lg:py-24 lg:px-8">
            <div>
              <span className="inline-flex items-center gap-2 rounded-full border border-blue-500/25 bg-blue-500/10 px-3 py-1 text-[11px] font-medium uppercase tracking-wider text-blue-300">
                <Sparkles className="h-3.5 w-3.5" />
                AI-Assisted Software Engineering Platform
              </span>
              <h1 className="mt-6 text-3xl font-extrabold leading-tight text-white sm:text-4xl lg:text-5xl">
                From complex requirements to structured software solutions.
              </h1>
              <p className="mt-5 max-w-2xl text-sm leading-relaxed text-slate-300 sm:text-base">
                An AI-assisted software engineering platform supporting the systematic development of
                disaster-response applications through requirements engineering, architecture design,
                project planning and application generation.
              </p>
              <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                <AuthActions isAuthenticated={isAuthenticated} />
              </div>
              <p className="mt-4 text-xs font-mono text-slate-500">
                Initial proof of concept: FloodShield
              </p>
            </div>

            <WorkflowPreview />
          </div>
        </section>

        {/* ============================================================= */}
        {/* PROBLEM STATEMENT */}
        {/* ============================================================= */}
        <section id="problem" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <SectionHeading
              eyebrow="The challenge"
              title="Disaster-response software must be built under pressure."
              description="Critical applications are needed quickly and must stay reliable as situations evolve. The engineering work before implementation is often the slowest part."
            />
            <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {PROBLEMS.map((problem) => {
                const Icon = problem.icon;
                return (
                  <article
                    key={problem.title}
                    className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-5"
                  >
                    <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/60 text-blue-400">
                      <Icon className="h-4.5 w-4.5" />
                    </span>
                    <h3 className="mt-4 text-sm font-semibold text-white">{problem.title}</h3>
                    <p className="mt-2 text-xs leading-relaxed text-slate-400">
                      {problem.description}
                    </p>
                  </article>
                );
              })}
            </div>
          </div>
        </section>

        {/* ============================================================= */}
        {/* ABOUT DISASTERFORGE */}
        {/* ============================================================= */}
        <section id="about" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto grid max-w-6xl gap-10 px-4 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,380px)] lg:gap-16 lg:px-8">
            <div>
              <SectionHeading
                eyebrow="About the platform"
                title="A structured engineering environment, not a generic code generator."
              />
              <div className="mt-6 space-y-4 text-sm leading-relaxed text-slate-300">
                <p>
                  <strong className="font-semibold text-white">DisasterForge</strong> is an AI-assisted
                  software engineering platform for rapid disaster-response application development. It
                  organizes a project into structured engineering stages and uses specialized AI agents
                  to help produce, refine and review engineering artifacts.
                </p>
                <p>
                  It was developed as a research-oriented academic project to study how role-based AI
                  agents can support software engineering in time-sensitive domains, while keeping
                  human oversight and traceability central to the workflow.
                </p>
                <p>
                  The platform is designed to be general-purpose across software engineering. Its
                  initial focus and validation domain is disaster-response application development.
                </p>
              </div>
            </div>

            <aside className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-6">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                At a glance
              </h3>
              <dl className="mt-4 space-y-4 text-sm">
                <div>
                  <dt className="text-[11px] font-mono uppercase tracking-wider text-slate-500">
                    What it is
                  </dt>
                  <dd className="mt-1 text-slate-300">
                    A reusable AI-assisted software engineering platform.
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-mono uppercase tracking-wider text-slate-500">
                    Why it exists
                  </dt>
                  <dd className="mt-1 text-slate-300">
                    To study and reduce the manual overhead of early engineering stages.
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-mono uppercase tracking-wider text-slate-500">
                    Engineering scope
                  </dt>
                  <dd className="mt-1 text-slate-300">
                    Requirements, architecture, planning and application generation.
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] font-mono uppercase tracking-wider text-slate-500">
                    Initial focus
                  </dt>
                  <dd className="mt-1 text-slate-300">
                    Disaster-response applications, demonstrated through FloodShield.
                  </dd>
                </div>
              </dl>
            </aside>
          </div>
        </section>

        {/* ============================================================= */}
        {/* ENGINEERING WORKFLOW */}
        {/* ============================================================= */}
        <section id="workflow" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <SectionHeading
              eyebrow="Engineering workflow"
              title="Four connected stages, from requirements to generated applications."
              description="Each stage produces structured artifacts that carry forward into the next, with review points for human oversight."
            />

            <ol className="relative mt-10 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              {WORKFLOW_STAGES.map((stage, index) => {
                const Icon = stage.icon;
                return (
                  <li
                    key={stage.title}
                    className="relative rounded-xl border border-[#1e293b] bg-[#0c101f] p-5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="flex h-10 w-10 items-center justify-center rounded-lg border border-blue-500/25 bg-blue-600/10 text-blue-400">
                        <Icon className="h-5 w-5" />
                      </span>
                      <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-slate-500">
                        Stage {index + 1}
                      </span>
                    </div>
                    <h3 className="mt-4 text-sm font-semibold text-white">{stage.title}</h3>
                    <p className="mt-2 text-xs leading-relaxed text-slate-400">
                      {stage.description}
                    </p>
                    <p className="mt-4 border-t border-slate-800 pt-3 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                      {stage.artifact}
                    </p>
                  </li>
                );
              })}
            </ol>

            <p className="mt-6 flex items-start gap-2 rounded-xl border border-slate-800 bg-[#0c101f]/60 px-4 py-3 text-xs leading-relaxed text-slate-400">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
              <span>
                The workflow emphasizes human review and traceable artifacts at each stage. Planned
                evaluation features, such as evidence-grounded generation and architecture scoring, are
                not part of the current implementation.
              </span>
            </p>
          </div>
        </section>

        {/* ============================================================= */}
        {/* PLATFORM CAPABILITIES */}
        {/* ============================================================= */}
        <section id="features" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <SectionHeading
              eyebrow="Platform capabilities"
              title="Capabilities available in the current implementation."
              description="The following describe functionality present in the existing platform and project documentation."
            />

            <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {CAPABILITIES.map((capability) => {
                const Icon = capability.icon;
                return (
                  <article
                    key={capability.title}
                    className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-5 transition-colors hover:border-slate-700"
                  >
                    <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/60 text-blue-400">
                      <Icon className="h-4.5 w-4.5" />
                    </span>
                    <h3 className="mt-4 text-sm font-semibold text-white">{capability.title}</h3>
                    <p className="mt-2 text-xs leading-relaxed text-slate-400">
                      {capability.description}
                    </p>
                  </article>
                );
              })}
            </div>
          </div>
        </section>

        {/* ============================================================= */}
        {/* PROOF OF CONCEPT */}
        {/* ============================================================= */}
        <section id="proof-of-concept" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <SectionHeading
              eyebrow="Proof of concept"
              title="FloodShield is the first application developed through DisasterForge."
              description="FloodShield serves as the platform's validation test case. It is a generated application, not a separate platform feature."
            />

            <div className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-6">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-lg border border-blue-500/25 bg-blue-600/10 text-blue-400">
                    <FolderGit2 className="h-5 w-5" />
                  </span>
                  <div>
                    <h3 className="text-sm font-semibold text-white">DisasterForge</h3>
                    <p className="text-[11px] font-mono text-slate-500">The platform</p>
                  </div>
                </div>
                <p className="mt-4 text-xs leading-relaxed text-slate-400">
                  A reusable, multi-tenant engineering platform centered on organizations, projects,
                  requirements, architecture, planning and application generation. It contains no
                  hard-coded flood-management business logic.
                </p>
              </div>

              <div className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-6">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-lg border border-amber-500/25 bg-amber-500/10 text-amber-400">
                    <ShieldCheck className="h-5 w-5" />
                  </span>
                  <div>
                    <h3 className="text-sm font-semibold text-white">FloodShield</h3>
                    <p className="text-[11px] font-mono text-slate-500">The proof of concept</p>
                  </div>
                </div>
                <p className="mt-4 text-xs leading-relaxed text-slate-400">
                  The initial disaster-response application planned and scaffolded through
                  DisasterForge to validate the platform's workflow.
                </p>
                <p className="mt-4 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  Planned scope
                </p>
                <ul className="mt-2 space-y-1.5">
                  {FLOODSHIELD_PLANNED_SCOPE.map((item) => (
                    <li key={item} className="flex items-start gap-2 text-xs text-slate-400">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-600" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        {/* ============================================================= */}
        {/* RESEARCH OVERVIEW */}
        {/* ============================================================= */}
        <section id="research" className="scroll-mt-20 border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,420px)] lg:gap-16">
              <div>
                <SectionHeading
                  eyebrow="Research overview"
                  title="An academic project in AI-assisted software engineering."
                  description="DisasterForge is a B.Tech Computer Science Engineering final-year research-oriented academic project. It provides a testbed to evaluate role-based AI multi-agent systems in software engineering."
                />
                <div className="mt-6 space-y-4 text-sm leading-relaxed text-slate-300">
                  <p>
                    The research focuses on the accuracy and speed of architectural synthesis, task
                    planning and boilerplate generation within critical, time-sensitive domains, rather
                    than simple code completion.
                  </p>
                  <p className="rounded-lg border border-slate-800 bg-[#0c101f]/60 px-4 py-3 text-xs text-slate-400">
                    Experimental evaluation is part of ongoing academic work. This page does not claim
                    experimental results, validation outcomes or published conclusions.
                  </p>
                </div>
              </div>

              <aside className="rounded-xl border border-[#1e293b] bg-[#0c101f] p-6">
                <div className="flex items-center gap-3">
                  <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700 bg-slate-800/60 text-blue-400">
                    <Target className="h-4.5 w-4.5" />
                  </span>
                  <h3 className="text-sm font-semibold text-white">Research questions</h3>
                </div>
                <ol className="mt-4 space-y-3">
                  {RESEARCH_QUESTIONS.map((question, index) => (
                    <li key={question} className="flex gap-3 text-xs leading-relaxed text-slate-300">
                      <span className="font-mono font-bold text-blue-400">RQ{index + 1}</span>
                      <span>{question}</span>
                    </li>
                  ))}
                </ol>
              </aside>
            </div>
          </div>
        </section>

        {/* ============================================================= */}
        {/* FINAL CALL TO ACTION */}
        {/* ============================================================= */}
        <section className="border-b border-[#1e293b] py-16 sm:py-20">
          <div className="mx-auto max-w-4xl px-4 text-center sm:px-6 lg:px-8">
            <div className="inline-flex items-center justify-center rounded-xl border border-blue-500/25 bg-blue-600/10 p-3 text-blue-400">
              <BookOpen className="h-6 w-6" />
            </div>
            <h2 className="mt-5 text-2xl font-bold text-white sm:text-3xl">
              Start structuring your next disaster-response project.
            </h2>
            <p className="mx-auto mt-3 max-w-2xl text-sm leading-relaxed text-slate-400 sm:text-base">
              {isAuthenticated
                ? 'Continue to your workspace to manage organizations, projects and engineering artifacts.'
                : 'Create an account to explore organizations, projects and the structured engineering workflow.'}
            </p>
            <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <AuthActions isAuthenticated={isAuthenticated} />
            </div>
          </div>
        </section>
      </main>

      {/* =============================================================== */}
      {/* FOOTER */}
      {/* =============================================================== */}
      <footer className="bg-[#090d1a]">
        <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 gap-8 md:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)]">
            <div>
              <div className="flex items-center gap-3">
                <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-blue-500/30 bg-blue-600/15 text-blue-400">
                  <ShieldCheck className="h-5 w-5" />
                </span>
                <span className="text-base font-bold tracking-wide text-white">DisasterForge</span>
              </div>
              <p className="mt-4 max-w-md text-xs leading-relaxed text-slate-400">
                An AI-assisted software engineering platform for rapid disaster-response application
                development, with an initial focus on requirements, architecture, planning and
                application generation.
              </p>
              <p className="mt-4 text-[11px] font-mono text-slate-500">
                B.Tech Computer Science Engineering final-year research project.
              </p>
            </div>

            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">Product</h3>
              <ul className="mt-4 space-y-2">
                {NAV_LINKS.map((link) => (
                  <li key={link.href}>
                    <a
                      href={link.href}
                      className="text-xs text-slate-400 transition-colors hover:text-white"
                    >
                      {link.label}
                    </a>
                  </li>
                ))}
                <li>
                  <a
                    href="#proof-of-concept"
                    className="text-xs text-slate-400 transition-colors hover:text-white"
                  >
                    Proof of concept
                  </a>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">Access</h3>
              <ul className="mt-4 space-y-2">
                {isAuthenticated ? (
                  <li>
                    <Link
                      to="/dashboard"
                      className="text-xs text-slate-400 transition-colors hover:text-white"
                    >
                      Go to Dashboard
                    </Link>
                  </li>
                ) : (
                  <>
                    <li>
                      <Link
                        to="/login"
                        className="text-xs text-slate-400 transition-colors hover:text-white"
                      >
                        Sign in
                      </Link>
                    </li>
                    <li>
                      <Link
                        to="/register"
                        className="text-xs text-slate-400 transition-colors hover:text-white"
                      >
                        Get started
                      </Link>
                    </li>
                  </>
                )}
              </ul>
            </div>
          </div>

          <div className="mt-10 border-t border-[#1e293b] pt-6">
            <p className="text-[11px] text-slate-500">
              DisasterForge — AI-Assisted Software Engineering Platform for Rapid Disaster-Response
              Application Development.
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
}
