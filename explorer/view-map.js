// MAP-013: Map tab. map.js is loaded only when the tab opens; #map/<table> centres a table.
import { q, registerView } from './core.js';

registerView({ id: 'map', route: arg => import('../map.js').then(m => m.openMap(q, arg)) });
