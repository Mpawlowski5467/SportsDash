import { useState, type ReactNode } from "react";

import { Button, SectionHead } from "../bs";
import { MastheadWordmark, SportsDashBall } from "../logo";
import SetupLoader from "./SetupLoader";
import SportsDashSpinner from "./SportsDashSpinner";
import SportsDashSplash from "./SportsDashSplash";

/**
 * Living demo of the mark and the loaders built on it, at `/#sd-loaders`
 * (App swaps it in when the hash matches), in whichever theme is set. Not
 * part of the app's routed surface.
 */
export default function LoaderGallery() {
  const [splashOpen, setSplashOpen] = useState(false);
  return (
    <div className="min-h-screen bg-ground px-4 py-10 text-ink sm:px-8">
      <div className="mx-auto flex max-w-[64rem] flex-col gap-8">
        <h1 className="bs-title m-0">Mark and loaders</h1>

        <Section title="Mark">
          {[120, 64, 34, 28].map((size) => (
            <SportsDashBall key={size} size={size} />
          ))}
          <MastheadWordmark className="text-3xl" />
        </Section>

        <Section title="Everyday spinner">
          <SportsDashSpinner />
        </Section>

        <Section title="End of setup">
          <SetupLoader />
        </Section>

        <Section title="Boot splash">
          <Button variant="solid" onClick={() => setSplashOpen(true)}>
            Show it
          </Button>
        </Section>
      </div>

      {splashOpen && (
        <SportsDashSplash>
          <Button onClick={() => setSplashOpen(false)}>Close</Button>
        </SportsDashSplash>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <SectionHead title={title} />
      <div className="bs-sheet flex flex-wrap items-center gap-8 p-7">{children}</div>
    </section>
  );
}
