import { forcePositions } from './graph-layout.js';

self.onmessage = ({ data }) => {
  try { self.postMessage({ positions: forcePositions(data.nodes, data.edges, data.randomize) }); }
  catch (error) { self.postMessage({ error: error.message }); }
};
