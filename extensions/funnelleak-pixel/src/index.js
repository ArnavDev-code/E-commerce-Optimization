// FunnelLeak AI storefront tracking: a Shopify web pixel.
// Runs in Shopify's sandbox, only for shoppers who allowed analytics.
// `settings.key` and `settings.endpoint` are filled in per store by the
// FunnelLeak backend (webPixelCreate), so the merchant never pastes code.
import {register} from '@shopify/web-pixels-extension';

register(({analytics, browser, settings}) => {
  const ENDPOINT = settings.endpoint;
  const KEY = settings.key;
  if (!ENDPOINT || !KEY) return;

  async function utmSource(url) {
    const match = /[?&]utm_source=([^&#]+)/.exec(url || '');
    if (match) {
      const value = decodeURIComponent(match[1]);
      await browser.sessionStorage.setItem('fl_utm', value);
      return value;
    }
    return (await browser.sessionStorage.getItem('fl_utm')) || null;
  }

  async function send(event, productIds) {
    const page = event.context.document;
    const url = page.location.href;
    fetch(ENDPOINT, {
      method: 'POST',
      keepalive: true,
      headers: {'Content-Type': 'text/plain'},
      body: JSON.stringify({
        key: KEY,
        event_id: event.id,
        event_type: event.name,
        client_id: event.clientId,
        timestamp: event.timestamp,
        product_ids: productIds.filter(Boolean).map(String).slice(0, 50),
        page_url: url,
        referrer: page.referrer || null,
        utm_source: await utmSource(url),
        user_agent: event.context.navigator.userAgent,
      }),
    }).catch(() => {});
  }

  analytics.subscribe('page_viewed', (e) => send(e, []));
  analytics.subscribe('product_viewed', (e) =>
    send(e, [e.data.productVariant?.product?.id]));
  analytics.subscribe('product_added_to_cart', (e) =>
    send(e, [e.data.cartLine?.merchandise?.product?.id]));
  for (const name of ['checkout_started', 'checkout_completed']) {
    analytics.subscribe(name, (e) =>
      send(e, (e.data.checkout?.lineItems || []).map((line) => line.variant?.product?.id)));
  }
});
