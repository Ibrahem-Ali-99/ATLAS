export type ShowcaseResponse = {
  status: number;
  body: unknown;
};

export type ShowcaseSnapshot = {
  version: number;
  session: {
    user: { id: string; email: string; full_name: string; email_verified: boolean };
    memberships: {
      id: string;
      organization_id: string;
      organization_name: string;
      organization_slug: string;
      role: "admin" | "staff";
    }[];
    csrf_token: string;
    demo?: boolean;
  };
  organization_id: string;
  responses: Record<string, ShowcaseResponse>;
  scenarios: Record<string, string | undefined> & {
    catalog?: {
      visitor_examples?: {
        id: string;
        title: string;
        prompt: string;
        module: string;
        kind: string;
        response?: string;
      }[];
      business_tools?: string[];
      assistant_threads?: unknown[];
    };
  };
  stream_replays: Record<string, unknown>;
};

export type ShowcaseManifest = {
  captured_at: string;
  source_commit: string;
  dataset: string;
  providers: Record<string, string>;
  organization_slug: string;
  organization_name: string;
  fixture_sha256: Record<string, string>;
};