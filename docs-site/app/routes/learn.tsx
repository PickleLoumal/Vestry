import { ArrowUpRight01Icon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import Link from "fumadocs-core/link";
import { DocsLayout } from "fumadocs-ui/layouts/docs";
import {
  DocsBody,
  DocsDescription,
  DocsPage,
  DocsTitle,
} from "fumadocs-ui/layouts/docs/page";
import { redirect, useParams } from "react-router";
import { DocsMobileHeader } from "@/components/docs-mobile-header";
import { DocsSidebarResizer } from "@/components/docs-sidebar-resizer";
import { docsSidebarComponents } from "@/components/docs-sidebar-tree";
import { baseOptions } from "@/lib/layout.shared";
import {
  findLearnLesson,
  learnChapters,
  learnLessons,
  learnPageTree,
} from "@/lib/learn";
import { retiredLearnDestination } from "@/lib/retired-routes";
import type { Route } from "./+types/learn";

export function meta() {
  return [
    { title: "Learn Vestry — Official lessons" },
    {
      name: "description",
      content:
        "Learn how Vestry uses financial context, tools, evidence, and controls to help you make financial decisions.",
    },
  ];
}

export function loader({ params }: Route.LoaderArgs) {
  const slug = params["*"];
  const destination = retiredLearnDestination(slug);
  if (destination) throw redirect(destination, 301);
  if (slug && !findLearnLesson(slug)) {
    throw new Response("Not found", { status: 404 });
  }
  return null;
}

export default function LearnPage() {
  const layoutOptions = baseOptions();
  const params = useParams();
  const slug = params["*"];
  const lesson = findLearnLesson(slug);

  return (
    <>
      <DocsLayout
        {...layoutOptions}
        tree={learnPageTree}
        sidebar={{
          collapsible: false,
          components: docsSidebarComponents,
        }}
        slots={{ ...layoutOptions.slots, header: DocsMobileHeader }}
        containerProps={{
          className: "vestry-docs-layout vestry-learn-layout",
        }}
      >
        <DocsPage
          toc={[]}
          className="vestry-docs-page vestry-learn-page"
          breadcrumb={{ enabled: false }}
          footer={{ enabled: false }}
          tableOfContent={{ enabled: false }}
          tableOfContentPopover={{ enabled: false }}
        >
          {lesson ? <LearnLesson lesson={lesson} /> : <LearnOverview />}
        </DocsPage>
      </DocsLayout>
      <DocsSidebarResizer />
    </>
  );
}

function LearnOverview() {
  return (
    <>
      <DocsTitle className="vestry-docs-title">Learn Vestry</DocsTitle>
      <DocsBody className="vestry-docs-body vestry-learn-body">
        <p>
          Learn to make financial decisions with Vestry: establish reliable
          inputs, compare scenarios, inspect Evidence, and verify the changes
          you authorize.
        </p>
        <p>
          Follow the course in order or choose a lesson for your current task.
          Practical workflows include monthly reviews, credit-card statements,
          Gmail receipts, and editable workbooks.
        </p>
        <p>
          The first chapter builds that mental model. The second follows one
          twelve-month plan from an initial idea through scenarios and
          execution. The third applies it to account insights, saved analysis,
          interrupted work, and a completed-month review.
        </p>
        <p>Let’s get started.</p>

        {learnChapters.map((chapter) => (
          <section
            key={chapter.number}
            id={`chapter-${chapter.number}`}
            className="vestry-learn-chapter"
          >
            <h2>{chapter.title}</h2>
            <p>{chapter.description}</p>

            <ul className="vestry-learn-lessons">
              {chapter.lessons.map((lesson) => (
                <li key={lesson.number}>
                  <Link
                    href={`/learn/${lesson.slug}`}
                    className="vestry-learn-lesson"
                  >
                    <span className="vestry-learn-lesson-copy">
                      <strong>{lesson.title}</strong>
                      <span>{lesson.description}</span>
                    </span>
                    <HugeiconsIcon
                      icon={ArrowUpRight01Icon}
                      className="vestry-learn-lesson-arrow"
                      size={17}
                      strokeWidth={1.6}
                      aria-hidden
                    />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}

        <p className="vestry-learn-note">
          Looking for setup instructions or product reference? Browse{" "}
          <Link href="/docs">Vestry Docs</Link>.
        </p>
      </DocsBody>
    </>
  );
}

function LearnLesson({ lesson }: { lesson: (typeof learnLessons)[number] }) {
  const lessonIndex = learnLessons.findIndex(
    (candidate) => candidate.slug === lesson.slug,
  );
  const previousLesson =
    lessonIndex > 0 ? learnLessons[lessonIndex - 1] : undefined;
  const nextLesson =
    lessonIndex < learnLessons.length - 1
      ? learnLessons[lessonIndex + 1]
      : undefined;

  return (
    <>
      <DocsTitle className="vestry-docs-title">{lesson.title}</DocsTitle>
      <DocsBody className="vestry-docs-body vestry-learn-body">
        <DocsDescription className="vestry-docs-description">
          {lesson.description}
        </DocsDescription>

        {lesson.introduction.map((paragraph) => (
          <p key={paragraph}>{paragraph}</p>
        ))}

        {lesson.sections.map((section) => (
          <section key={section.title} className="vestry-learn-content-section">
            <h2>{section.title}</h2>
            {section.paragraphs.map((paragraph) => (
              <p key={paragraph}>{paragraph}</p>
            ))}
            {section.bullets ? (
              <ul>
                {section.bullets.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            ) : null}
            {section.takeaway ? (
              <blockquote>
                <p>{section.takeaway}</p>
              </blockquote>
            ) : null}
          </section>
        ))}

        <h2>Go deeper in Docs</h2>
        <p>
          Read the related guide when you are ready to use this concept in
          Vestry.
        </p>
        <p>
          <Link href={lesson.docsHref}>Read {lesson.docsTitle}</Link>
        </p>

        <nav className="vestry-learn-pagination" aria-label="Lesson navigation">
          {previousLesson ? (
            <Link href={`/learn/${previousLesson.slug}`}>
              <span>Previous</span>
              {previousLesson.title}
            </Link>
          ) : (
            <Link href="/learn">
              <span>Overview</span>
              Learn Vestry
            </Link>
          )}
          {nextLesson ? (
            <Link href={`/learn/${nextLesson.slug}`}>
              <span>Next</span>
              {nextLesson.title}
            </Link>
          ) : (
            <Link href="/docs">
              <span>Reference</span>
              Browse Vestry Docs
            </Link>
          )}
        </nav>
      </DocsBody>
    </>
  );
}
