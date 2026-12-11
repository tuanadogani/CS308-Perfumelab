# Sprint Backlog: Final Demo

30 backlog items planned for the remaining sprints before the final demo.
They were imported into Jira (project `SCRUM`) from a CSV file; Jira is the source of truth for status and assignees.

Most items cover **Requirement 13 (live support chat, 13%)**, which is not implemented yet.

| # | Summary | Type | Priority | Labels |
|---|---|---|---|---|
| 1 | Live chat: Conversation, Message and Attachment data models | Task | Highest | req13, backend |
| 2 | Live chat: set up Django Channels (ASGI) for real-time messaging | Task | Highest | req13, backend |
| 3 | Live chat: WebSocket consumer for customer <-> agent messages | Story | Highest | req13, backend |
| 4 | Live chat: API to start a conversation as guest or logged-in customer | Story | Highest | req13, backend |
| 5 | Live chat: attachment upload (PDF, image, video) with type/size checks | Story | High | req13, backend, security |
| 6 | Live chat: agent queue API - list waiting chats and claim one | Story | Highest | req13, backend |
| 7 | Live chat: customer context API for agents (orders, delivery status, wishlist, cart) | Story | High | req13, backend |
| 8 | Live chat: permissions - only the owner customer and the claimed agent can read a chat | Task | High | req13, req17, backend, security |
| 9 | Live chat: close / resolve a conversation and keep its history | Story | Medium | req13, backend, frontend |
| 10 | Live chat: chat widget available on every page | Story | Highest | req13, frontend |
| 11 | Live chat: keep a guest's chat session after page reload | Task | Medium | req13, frontend |
| 12 | Live chat: send and show attachments in the chat UI | Story | High | req13, frontend |
| 13 | Live chat: support agent dashboard with conversation queue and claim button | Story | Highest | req13, frontend |
| 14 | Live chat: agent conversation view with customer context panel | Story | High | req13, frontend |
| 15 | Live chat: backend unit tests (models, API, permissions, WebSocket consumer) | Task | High | req13, tests |
| 16 | Live chat: frontend tests for chat widget and agent dashboard | Task | High | req13, tests |
| 17 | Configure SMTP so invoice and refund emails are actually delivered | Task | Highest | req4, req16, backend |
| 18 | Product manager: enter product cost when adding a product | Story | High | req11, req12, frontend |
| 19 | Test: discount notifies customers who have the product in their wishlist | Task | Medium | req11, tests |
| 20 | Test: refund amount uses the discounted purchase price after the campaign ends | Task | Medium | req16, tests |
| 21 | End-to-end test of the purchase flow (guest cart -> login -> checkout -> invoice) | Task | High | req1, req3, req4, tests |
| 22 | Concurrency test: many users of different roles working at the same time | Task | Medium | req18, tests |
| 23 | Security review: sensitive data storage and role separation | Task | High | req17, security |
| 24 | Responsive layout for admin panels (sales, product manager, support) | Story | Medium | req6, frontend |
| 25 | UI polish pass on shop, product and checkout pages | Task | Medium | req6, frontend |
| 26 | Ignore frontend/.vite build cache in git | Task | Low | chore |
| 27 | Demo data: orders in every status, refunds and discounts | Task | High | demo, backend |
| 28 | Update README: setup for macOS/Windows, SMTP and test database | Task | Medium | docs |
| 29 | Final demo script: walkthrough of all 18 requirements by role | Task | High | demo |
| 30 | Merge feature branches into main and tag the final release | Task | Medium | chore |

## Descriptions

1. **Live chat: Conversation, Message and Attachment data models**: Django models for support conversations (guest or customer, status: waiting/active/closed, assigned agent), messages and file attachments. Requirement 13.
2. **Live chat: set up Django Channels (ASGI) for real-time messaging**: Add Django Channels and an ASGI server so messages are delivered in real time over WebSockets. Requirement 13.
3. **Live chat: WebSocket consumer for customer <-> agent messages**: Customer and the claimed agent exchange text messages in real time in the same conversation. Requirement 13.
4. **Live chat: API to start a conversation as guest or logged-in customer**: Customers can start a chat from any page without logging in. If logged in, the conversation is linked to their account. Requirement 13.
5. **Live chat: attachment upload (PDF, image, video) with type/size checks**: Upload endpoint for chat attachments. Only PDF, image and video types, with a size limit. Requirement 13 and 17.
6. **Live chat: agent queue API - list waiting chats and claim one**: Support agents see the queue of active conversations and claim one; a claimed chat cannot be claimed by another agent. Requirement 13.
7. **Live chat: customer context API for agents (orders, delivery status, wishlist, cart)**: When the customer is logged in, the agent can see previous orders, delivery status, wishlist items and cart contents. Requirement 13.
8. **Live chat: permissions - only the owner customer and the claimed agent can read a chat**: Role and ownership checks for every chat endpoint and WebSocket connection. Requirement 13 and 17.
9. **Live chat: close / resolve a conversation and keep its history**: Agent can close a conversation; closed chats leave the queue but their history stays readable. Requirement 13.
10. **Live chat: chat widget available on every page**: Floating chat button in the layout that opens the chat on any page, for guests and customers. Requirement 13.
11. **Live chat: keep a guest's chat session after page reload**: Store the guest conversation token in the browser so the guest does not lose the chat when navigating or refreshing. Requirement 13.
12. **Live chat: send and show attachments in the chat UI**: Customer and agent can attach files and open/preview images, PDFs and videos in the chat. Requirement 13.
13. **Live chat: support agent dashboard with conversation queue and claim button**: Agent panel listing waiting conversations in real time with a claim action. Requirement 13.
14. **Live chat: agent conversation view with customer context panel**: Agent chat screen with a side panel showing the customer's orders, delivery status and wishlist. Requirement 13.
15. **Live chat: backend unit tests (models, API, permissions, WebSocket consumer)**: Unit tests for the chat backend, including permission and claim race cases.
16. **Live chat: frontend tests for chat widget and agent dashboard**: Vitest tests for the chat widget and agent dashboard components.
17. **Configure SMTP so invoice and refund emails are actually delivered**: Set EMAIL_BACKEND/SMTP settings on the demo machine and verify the invoice PDF and refund approval emails arrive. Requirement 4 and 16.
18. **Product manager: enter product cost when adding a product**: Add a cost field to the product manager's product form (defaults to 50% of the price when empty) so profit/loss uses it. Requirement 11.
19. **Test: discount notifies customers who have the product in their wishlist**: End-to-end check that setting a discount updates the price and notifies wishlist users. Requirement 11.
20. **Test: refund amount uses the discounted purchase price after the campaign ends**: Verify that a product bought on discount is refunded at the price paid, not the current price. Requirement 16.
21. **End-to-end test of the purchase flow (guest cart -> login -> checkout -> invoice)**: Scripted walkthrough of the full purchase flow including cart merge after login.
22. **Concurrency test: many users of different roles working at the same time**: Load/concurrency test with parallel customers, sales and product managers. Requirement 18.
23. **Security review: sensitive data storage and role separation**: Check that passwords, card data, invoices and accounts are hashed/encrypted and that no endpoint mixes role privileges. Requirement 17.
24. **Responsive layout for admin panels (sales, product manager, support)**: Make the admin dashboards usable on smaller screens. Requirement 6.
25. **UI polish pass on shop, product and checkout pages**: Consistent spacing, loading states and empty states across customer pages. Requirement 6.
26. **Ignore frontend/.vite build cache in git**: frontend/.vite is generated by Vite and shows up as an untracked folder; add it to .gitignore.
27. **Demo data: orders in every status, refunds and discounts**: Seed command that creates realistic demo data for all roles before the final demo.
28. **Update README: setup for macOS/Windows, SMTP and test database**: Document how to run the project, configure email and create the test_perfume database.
29. **Final demo script: walkthrough of all 18 requirements by role**: Prepare the order of the final demo and who presents which requirement.
30. **Merge feature branches into main and tag the final release**: Open and review PRs for all feature branches, merge into main and tag the release used in the final demo.
