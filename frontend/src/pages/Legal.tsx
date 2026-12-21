import React from 'react';
import { Link } from 'react-router-dom';
import { BrandMark } from '../components/common/BrandMark';

const SUPPORT_EMAIL = (import.meta.env.VITE_SUPPORT_EMAIL as string | undefined) || '';
const UPDATED = 'December 2026';

const Page: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div className="min-h-screen bg-slate-50">
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-3xl items-center justify-between px-5 py-4">
        <Link to="/login" className="flex items-center gap-3">
          <BrandMark className="h-8 w-8" />
          <span className="font-display text-base font-semibold tracking-tight text-slate-900">FunnelLeak AI</span>
        </Link>
        <nav className="flex gap-4 text-sm text-slate-600">
          <Link to="/privacy" className="hover:text-slate-900">Privacy</Link>
          <Link to="/terms" className="hover:text-slate-900">Terms</Link>
        </nav>
      </div>
    </header>
    <main className="mx-auto max-w-3xl px-5 py-10">
      <h1 className="font-display text-3xl font-semibold text-slate-900">{title}</h1>
      <p className="mt-1 text-sm text-slate-500">Last updated {UPDATED}</p>
      <div className="mt-8 space-y-8 text-sm leading-relaxed text-slate-700 [&_h2]:mb-2 [&_h2]:text-base [&_h2]:font-semibold [&_h2]:text-slate-900 [&_ul]:ml-5 [&_ul]:list-disc [&_ul]:space-y-1">
        {children}
      </div>
    </main>
  </div>
);

const Contact: React.FC = () =>
  SUPPORT_EMAIL ? (
    <a className="font-semibold text-blue-600 hover:underline" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
  ) : (
    <span>the support contact given when you were onboarded</span>
  );

export const Privacy: React.FC = () => (
  <Page title="Privacy Policy">
    <section>
      <h2>What FunnelLeak AI is</h2>
      <p>
        FunnelLeak AI reads your Shopify store and the analytics tools you connect, finds where visitors and revenue
        are lost, and suggests changes. This page explains what we keep and why.
      </p>
    </section>
    <section>
      <h2>What we store</h2>
      <ul>
        <li><b>Your account:</b> name, email address and a salted hash of your password (never the password itself).</li>
        <li><b>Shopify data:</b> products, variants, inventory, and orders (totals, dates, line items). We do not store your customers’ names, emails, phone numbers or addresses.</li>
        <li><b>Storefront events</b> if you turn on tracking: page, product, cart and checkout events tied to an anonymous session identifier, with no personal details.</li>
        <li><b>Connected tools</b> (Google Analytics 4, PostHog, Mixpanel, Google Ads, Meta Ads, Klaviyo, Judge.me, Microsoft Clarity): daily totals and summaries such as sessions, views, spend and ratings, not individual shoppers.</li>
        <li><b>Credentials</b> for those connections (access tokens and API keys), encrypted before they are saved.</li>
        <li><b>Results we generate:</b> detected leaks, recommendations and the experiments you record.</li>
      </ul>
    </section>
    <section>
      <h2>How we use it</h2>
      <p>
        Only to show you your own dashboard, find revenue leaks, and generate recommendations. We do not sell your data
        and we do not use it for advertising.
      </p>
    </section>
    <section>
      <h2>AI processing</h2>
      <p>
        Recommendations can be written by a third-party AI model (Google Gemini). This happens only if you switch on AI
        consent in your account. What is sent is a summary of numbers and product names, with no customer personal data.
        Without consent we use built-in rules instead.
      </p>
    </section>
    <section>
      <h2>Who else handles data</h2>
      <ul>
        <li>Our hosting and database provider, to run the service.</li>
        <li>Google, only for AI recommendations you have consented to.</li>
        <li>An email provider, to send password-reset and confirmation emails.</li>
        <li>The tools you connect, which we read from using the access you grant.</li>
      </ul>
    </section>
    <section>
      <h2>Keeping and deleting data</h2>
      <p>
        We keep your data while your account is open. In <Link to="/settings" className="font-semibold text-blue-600 hover:underline">Settings</Link>{' '}
        you can download a copy and permanently delete your account and everything imported for your stores. If you
        uninstall the app from Shopify, Shopify asks us to erase that shop’s data and we do so. Disconnecting a tool
        clears its credentials.
      </p>
    </section>
    <section>
      <h2>Security</h2>
      <p>
        Connections use HTTPS, saved credentials are encrypted, and each merchant can only see their own stores. No
        system is perfectly secure, so please use a strong, unique password.
      </p>
    </section>
    <section>
      <h2>Your rights and contact</h2>
      <p>
        You can access, correct, export and delete your data yourself in Settings. For anything else, or questions
        about this policy, contact <Contact />.
      </p>
    </section>
  </Page>
);

export const Terms: React.FC = () => (
  <Page title="Terms of Service">
    <section>
      <h2>Using FunnelLeak AI</h2>
      <p>
        By creating an account you agree to these terms. You must be authorized to connect the Shopify store and
        accounts you link, and you are responsible for activity under your login.
      </p>
    </section>
    <section>
      <h2>Acceptable use</h2>
      <ul>
        <li>Do not connect stores or accounts you do not have permission to use.</li>
        <li>Do not attempt to access other merchants’ data, overload the service, or reverse engineer it.</li>
        <li>Do not use the service to break the terms of Shopify or any connected tool.</li>
      </ul>
    </section>
    <section>
      <h2>Recommendations are guidance, not guarantees</h2>
      <p>
        Leak sizes, revenue estimates and recommendations are calculated from your data and may be written with the
        help of AI. They are directional and can be wrong. Test changes before relying on them, and decide for
        yourself what to change in your store.
      </p>
    </section>
    <section>
      <h2>Your data</h2>
      <p>
        Your data remains yours. We use it only to provide the service as described in the{' '}
        <Link to="/privacy" className="font-semibold text-blue-600 hover:underline">Privacy Policy</Link>.
      </p>
    </section>
    <section>
      <h2>Availability and changes</h2>
      <p>
        We work to keep the service running but do not promise it will always be available or error-free. Connected
        tools can change or limit their access, which may affect what we can show. We may update these terms; if the
        changes are significant we will tell you.
      </p>
    </section>
    <section>
      <h2>Ending your account</h2>
      <p>You can delete your account any time in Settings. We may suspend accounts that break these terms.</p>
    </section>
    <section>
      <h2>Liability</h2>
      <p>
        The service is provided “as is”. To the extent the law allows, we are not liable for lost profits or indirect
        losses arising from its use.
      </p>
    </section>
    <section>
      <h2>Contact</h2>
      <p>Questions about these terms: <Contact />.</p>
    </section>
  </Page>
);
