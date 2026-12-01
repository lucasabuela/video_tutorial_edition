import { createServer, connect, type Socket } from "node:net";

/**
 * Forwards TCP connections so that a test can really cut them. Chrome's offline
 * mode does not stop an upload that has already started.
 */
export async function startRelay(port: number, targetPort: number) {
  const sockets = new Set<Socket>();
  let connected = true;

  function track(socket: Socket) {
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
    // Cutting a connection can cause errors on both sides.
    socket.on("error", () => socket.destroy());
  }

  const server = createServer((client) => {
    track(client);
    if (!connected) {
      client.destroy();
      return;
    }
    const target = connect({ host: "localhost", port: targetPort });
    track(target);
    client.on("close", () => target.destroy());
    target.on("close", () => client.destroy());
    client.pipe(target).pipe(client);
  });
  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen({ host: "localhost", port }, resolve);
  });

  function cut() {
    connected = false;
    for (const socket of sockets) socket.destroy();
  }

  return {
    cut,
    restore() {
      connected = true;
    },
    async close() {
      cut();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}
