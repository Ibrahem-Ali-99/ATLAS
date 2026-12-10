import { ShowcaseRootRedirect } from "@/app/showcase-root";
import { Workspace } from "@/presentation/workspace";
import { showcaseEnabled } from "@/showcase/config.ts";

export default function Page() {
  if (showcaseEnabled()) {
    return <ShowcaseRootRedirect />;
  }
  return <Workspace />;
}
