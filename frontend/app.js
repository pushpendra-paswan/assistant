const sidebar = document.getElementById("sidebar");
const conversationList = document.getElementById("conversations");
const documentList = document.getElementById("documents");
const fileInput = document.getElementById("file");
const uploadButton = document.getElementById("upload");
const noteList = document.getElementById("notes");
const messageList = document.getElementById("messages");
const form = document.getElementById("form");
const input = document.getElementById("input");
const sendButton = document.getElementById("send");

let currentId = null; // null is a new chat, which is created when its first message is sent
let busy = false;

// While busy, the user cannot send, or use anything in the sidebar.
function setBusy(value) {
  busy = value;
  sidebar.disabled = value;
  sendButton.disabled = value;
}

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    // Our own errors are JSON with a readable "detail". Other errors may not be.
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : `The request failed with status ${response.status}.`
    );
  }
  return response;
}

function addMessage(role, text) {
  const element = document.createElement("div");
  element.className = `message ${role}`;
  element.textContent = text;
  messageList.append(element);
  messageList.scrollTop = messageList.scrollHeight;
  return element;
}

async function loadConversations() {
  const response = await request("/conversations");
  const conversations = await response.json();

  conversationList.replaceChildren();
  for (const conversation of conversations) {
    const openButton = document.createElement("button");
    openButton.className = "title";
    openButton.textContent = conversation.title;
    openButton.title = conversation.title;
    openButton.onclick = () => openConversation(conversation.id);

    const deleteButton = document.createElement("button");
    deleteButton.textContent = "✕";
    deleteButton.ariaLabel = `Delete ${conversation.title}`;
    deleteButton.onclick = () => deleteConversation(conversation);

    const item = document.createElement("li");
    item.classList.toggle("current", conversation.id === currentId);
    item.append(openButton, deleteButton);
    conversationList.append(item);
  }
}

function newChat() {
  currentId = null;
  messageList.replaceChildren();
  conversationList.querySelector(".current")?.classList.remove("current");
  input.focus();
}

async function openConversation(id) {
  setBusy(true);
  try {
    const response = await request(`/conversations/${id}/messages`);
    const messages = await response.json();
    currentId = id;
    messageList.replaceChildren();
    for (const message of messages) {
      addMessage(message.role, message.content);
    }
    await loadConversations();
  } catch (error) {
    addMessage("error", error.message);
  }
  setBusy(false);
  input.focus();
}

async function deleteConversation(conversation) {
  if (!confirm(`Delete "${conversation.title}"?`)) return;

  setBusy(true);
  try {
    await request(`/conversations/${conversation.id}`, { method: "DELETE" });
    if (conversation.id === currentId) newChat();
    await loadConversations();
  } catch (error) {
    addMessage("error", error.message);
  }
  setBusy(false);
}

async function loadDocuments() {
  const response = await request("/documents");
  const documents = await response.json();

  documentList.replaceChildren();
  for (const doc of documents) {
    const name = document.createElement("span");
    name.className = "title";
    name.textContent = doc.filename;
    name.title = doc.filename;

    const deleteButton = document.createElement("button");
    deleteButton.textContent = "✕";
    deleteButton.ariaLabel = `Delete ${doc.filename}`;
    deleteButton.onclick = () => deleteDocument(doc);

    const item = document.createElement("li");
    item.append(name, deleteButton);
    documentList.append(item);
  }
}

async function uploadDocument(file) {
  const body = new FormData();
  body.append("file", file);

  setBusy(true);
  uploadButton.textContent = "Uploading...";
  try {
    await request("/documents", { method: "POST", body });
    await loadDocuments();
  } catch (error) {
    addMessage("error", error.message);
  }
  uploadButton.textContent = "Upload PDF";
  setBusy(false);
}

async function deleteDocument(doc) {
  if (!confirm(`Delete "${doc.filename}"?`)) return;

  setBusy(true);
  try {
    await request(`/documents/${doc.id}`, { method: "DELETE" });
    await loadDocuments();
  } catch (error) {
    addMessage("error", error.message);
  }
  setBusy(false);
}

async function loadNotes() {
  const response = await request("/notes");
  const notes = await response.json();

  noteList.replaceChildren();
  for (const note of notes) {
    const title = document.createElement("summary");
    title.textContent = note.title;

    const content = document.createElement("p");
    content.textContent = note.content;

    // <details> shows only its summary until the user clicks it.
    const details = document.createElement("details");
    details.append(title, content);

    const item = document.createElement("li");
    item.append(details);
    noteList.append(item);
  }
}

async function sendMessage(content) {
  setBusy(true);
  addMessage("user", content);
  const reply = addMessage("assistant", "");

  try {
    if (currentId === null) {
      const response = await request("/conversations", { method: "POST" });
      currentId = (await response.json()).id;
    }

    const response = await request(`/conversations/${currentId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    });
    // The server has set the title by now, so the list can show it.
    await loadConversations();

    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let finished = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      // One network chunk can hold part of an event or several events. Every
      // complete event ends with a blank line, so the last piece is incomplete.
      buffer += value;
      const events = buffer.split("\n\n");
      buffer = events.pop();

      for (const eventText of events) {
        const event = JSON.parse(eventText.slice("data: ".length));
        if (event.type === "token") {
          // Follow the reply, unless the user has scrolled up to read.
          const atBottom =
            messageList.scrollHeight - messageList.scrollTop - messageList.clientHeight < 50;
          reply.textContent += event.text;
          if (atBottom) messageList.scrollTop = messageList.scrollHeight;
        } else if (event.type === "error") {
          throw new Error(event.message);
        } else if (event.type === "done") {
          finished = true;
        }
      }
    }
    if (!finished) throw new Error("The connection was lost before the reply ended.");
  } catch (error) {
    if (reply.textContent === "") reply.remove();
    addMessage("error", error.message);
  }
  // Also after an error, because a note may have been saved before it.
  await loadNotes().catch((error) => addMessage("error", error.message));
  setBusy(false);
}

document.getElementById("new-chat").onclick = newChat;

uploadButton.onclick = () => fileInput.click();

fileInput.onchange = () => {
  const file = fileInput.files[0];
  // Without this, choosing the same file again would not fire "change".
  fileInput.value = "";
  uploadDocument(file);
};

form.onsubmit = (event) => {
  event.preventDefault();
  const content = input.value.trim();
  if (busy || content === "") return;
  input.value = "";
  sendMessage(content);
};

input.onkeydown = (event) => {
  // isComposing: Enter also confirms a word in some languages' keyboards.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
};

loadConversations().catch((error) => addMessage("error", error.message));
loadDocuments().catch((error) => addMessage("error", error.message));
loadNotes().catch((error) => addMessage("error", error.message));
