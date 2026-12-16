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

// While busy, the user cannot send, or use anything in the sidebar. While an
// approval is waiting, only this chat is blocked and the sidebar still works.
function setBusy(value) {
  busy = value;
  const waiting = messageList.querySelector(".approval") !== null;
  sidebar.disabled = busy;
  input.disabled = waiting;
  sendButton.disabled = busy || waiting;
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

function addApproval(notes) {
  const card = document.createElement("div");
  card.className = "approval";

  const heading = document.createElement("h3");
  heading.textContent = notes.length === 1 ? "Save this note?" : `Save these ${notes.length} notes?`;
  card.append(heading);

  for (const note of notes) {
    const title = document.createElement("strong");
    title.textContent = note.title;
    const content = document.createElement("p");
    content.textContent = note.content;
    card.append(title, content);
  }

  const approveButton = document.createElement("button");
  approveButton.textContent = "Approve";
  approveButton.onclick = () => sendDecision(true);
  const rejectButton = document.createElement("button");
  rejectButton.textContent = "Reject";
  rejectButton.onclick = () => sendDecision(false);

  // Disabling the fieldset disables both buttons.
  const buttons = document.createElement("fieldset");
  buttons.append(approveButton, rejectButton);
  card.append(buttons);

  messageList.append(card);
  messageList.scrollTop = messageList.scrollHeight;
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
  // The chat that was open may have had a waiting approval.
  input.disabled = false;
  sendButton.disabled = busy;
  input.focus();
}

async function openConversation(id) {
  setBusy(true);
  try {
    const response = await request(`/conversations/${id}/messages`);
    const chat = await response.json();
    currentId = id;
    messageList.replaceChildren();
    for (const message of chat.messages) {
      addMessage(message.role, message.content);
    }
    if (chat.approval !== null) addApproval(chat.approval.notes);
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

// Sends a message or a decision and shows the reply while it arrives.
async function streamReply(url, body) {
  const reply = addMessage("assistant", "");
  let approvalNotes = null;

  try {
    const response = await request(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    // The server has accepted the decision, so its card is no longer needed.
    messageList.querySelector(".approval")?.remove();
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
        // Follow the reply, unless the user has scrolled up to read.
        const atBottom =
          messageList.scrollHeight - messageList.scrollTop - messageList.clientHeight < 50;
        if (event.type === "token") {
          reply.textContent += event.text;
        } else if (event.type === "plan") {
          const plan = document.createElement("ol");
          plan.className = "plan";
          for (const step of event.steps) {
            const item = document.createElement("li");
            item.textContent = step;
            plan.append(item);
          }
          reply.before(plan);
        } else if (event.type === "approval") {
          approvalNotes = event.notes;
        } else if (event.type === "error") {
          throw new Error(event.message);
        } else if (event.type === "done") {
          finished = true;
        }
        if (atBottom) messageList.scrollTop = messageList.scrollHeight;
      }
    }
    if (!finished) throw new Error("The connection was lost before the reply ended.");
  } finally {
    // Empty after an error, or when the assistant only asked for approval.
    if (reply.textContent === "") reply.remove();
    // Also after an error, because a note may have been saved before it.
    await loadNotes().catch((error) => addMessage("error", error.message));
  }
  // Only now, because the server accepts a decision after the reply has ended.
  if (approvalNotes !== null) addApproval(approvalNotes);
}

async function sendMessage(content) {
  setBusy(true);
  addMessage("user", content);
  try {
    if (currentId === null) {
      const response = await request("/conversations", { method: "POST" });
      currentId = (await response.json()).id;
    }
    await streamReply(`/conversations/${currentId}/messages`, { content });
  } catch (error) {
    addMessage("error", error.message);
  }
  setBusy(false);
}

async function sendDecision(approved) {
  const buttons = messageList.querySelector(".approval fieldset");
  buttons.disabled = true;
  setBusy(true);
  try {
    await streamReply(`/conversations/${currentId}/approve`, { approved });
  } catch (error) {
    addMessage("error", error.message);
    // If the card is still there, the decision did not arrive. Allow another try.
    buttons.disabled = false;
  }
  setBusy(false);
  input.focus();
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
