/* System-framework boundary for Vestry Messages. No third-party runtime. */
ObjC.import('Foundation');

function fail(code, message, cause) {
  const error = new Error(message);
  error.messagesCode = code;
  if (cause) {
    error.diagnostic = String(cause.diagnostic || cause.message || '');
    error.errorNumber = cause.errorNumber;
  }
  throw error;
}

function isNil(value) {
  return value === null || value === undefined || (typeof value.isNil === 'function' && value.isNil());
}

function plain(value) {
  return value === undefined || value === null ? '' : String(ObjC.unwrap(value) || '');
}

function decodeBodies(bodies) {
  return bodies.map(function (encoded) {
    if (!encoded) return null;
    const data = $.NSData.alloc.initWithBase64EncodedStringOptions($(encoded), 0);
    if (isNil(data) || data.length === 0) return null;
    try {
      // Modern Messages attributedBody uses NSArchiver's streamtyped format.
      // Keyed archives are supported separately, using Apple's own decoder.
      const header = plain($.NSString.alloc.initWithDataEncoding(data, $.NSISOLatin1StringEncoding));
      const value = header.indexOf('bplist') === 0
        ? $.NSKeyedUnarchiver.unarchiveObjectWithData(data)
        : $.NSUnarchiver.unarchiveObjectWithData(data);
      if (isNil(value)) fail('messages_body_decode_failed', 'The archived message could not be decoded.');
      if (value.isKindOfClass($.NSAttributedString)) return plain(value.string);
      if (value.isKindOfClass($.NSString)) return plain(value);
      fail('messages_body_decode_failed', 'The archived message is not text.');
    } catch (error) {
      fail('messages_body_decode_failed', 'The archived message could not be decoded.', error);
    }
  });
}

function directHandle(value) {
  return value.indexOf('@') > 0 || /^[+0-9][0-9 ()+.-]*$/.test(value);
}

function normalizedHandle(value) {
  return value.indexOf('@') > 0 ? value.toLowerCase() : value.replace(/[ ()+.-]/g, '');
}

function contactKeysToFetch() {
  ObjC.import('Contacts');
  // Explicit bridging preserves CNKeyDescriptor objects. Implicit JS-array
  // conversion turns the formatter descriptor into an NSDictionary.
  return $([$.CNContactIdentifierKey, $.CNContactGivenNameKey, $.CNContactFamilyNameKey,
    $.CNContactOrganizationNameKey, $.CNContactPhoneNumbersKey, $.CNContactEmailAddressesKey,
    $.CNContactFormatter.descriptorForRequiredKeysForStyle($.CNContactFormatterStyleFullName)]);
}

function resolveContacts(query) {
  ObjC.import('Contacts');
  const status = Number($.CNContactStore.authorizationStatusForEntityType($.CNEntityTypeContacts));
  if (status !== 3 && status !== 4) {
    fail('messages_contacts_permission_required', 'Grant Contacts access to resolve contact names.');
  }
  const store = $.CNContactStore.alloc.init;
  let predicate;
  if (query.indexOf('@') > 0) {
    predicate = $.CNContact.predicateForContactsMatchingEmailAddress($(query));
  } else if (directHandle(query)) {
    predicate = $.CNContact.predicateForContactsMatchingPhoneNumber($.CNPhoneNumber.phoneNumberWithStringValue($(query)));
  } else {
    predicate = $.CNContact.predicateForContactsMatchingName($(query));
  }
  const nativeError = Ref();
  const contacts = store.unifiedContactsMatchingPredicateKeysToFetchError(predicate, contactKeysToFetch(), nativeError);
  if (isNil(contacts)) {
    const error = new Error('Contacts could not be read.');
    error.messagesCode = 'messages_contacts_unavailable';
    if (!isNil(nativeError[0])) {
      error.errorNumber = Number(nativeError[0].code);
      error.diagnostic = plain(nativeError[0].domain) + ': ' + plain(nativeError[0].localizedDescription);
    }
    throw error;
  }
  const result = [];
  const seen = {};
  for (let index = 0; index < Number(contacts.count); index++) {
    const contact = contacts.objectAtIndex(index);
    const name = plain($.CNContactFormatter.stringFromContactStyle(contact, $.CNContactFormatterStyleFullName)) || plain(contact.organizationName);
    const handles = [];
    for (let phone = 0; phone < Number(contact.phoneNumbers.count); phone++) {
      handles.push(plain(contact.phoneNumbers.objectAtIndex(phone).value.stringValue));
    }
    for (let email = 0; email < Number(contact.emailAddresses.count); email++) {
      handles.push(plain(contact.emailAddresses.objectAtIndex(email).value));
    }
    handles.forEach(function (handle) {
      const normalized = normalizedHandle(handle);
      if (directHandle(query) && normalized !== normalizedHandle(query)) return;
      const identity = plain(contact.identifier) + ':' + normalized;
      if (handle && !seen[identity]) {
        seen[identity] = true;
        result.push({handle: handle, name: name, contact_id: plain(contact.identifier)});
      }
    });
  }
  return result;
}

function contactAuthorizationStatus() {
  const status = Number($.CNContactStore.authorizationStatusForEntityType($.CNEntityTypeContacts));
  if (status === 3 || status === 4) return 'granted';
  if (status === 1) return 'restricted';
  if (status === 2) return 'denied';
  return 'unavailable';
}

function requestContactsAccess(timeoutSeconds) {
  ObjC.import('Contacts');
  const previous = contactAuthorizationStatus();
  if (previous !== 'unavailable') return {status: previous};
  const store = $.CNContactStore.alloc.init;
  let finished = false;
  let result = 'unavailable';
  // Contacts.bridgesupport describes this block as void(BOOL, id). JXA
  // converts the JS callback using that system-provided signature.
  store.requestAccessForEntityTypeCompletionHandler($.CNEntityTypeContacts, function (granted, error) {
    result = granted ? 'granted' : contactAuthorizationStatus();
    finished = true;
  });
  const deadline = Date.now() + timeoutSeconds * 1000;
  while (!finished && Date.now() < deadline) {
    $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.05));
  }
  return {status: finished ? result : 'unavailable'};
}

function decodeImage(path) {
  ObjC.import('AppKit');
  const image = $.NSImage.alloc.initWithContentsOfFile($(path));
  if (isNil(image)) fail('messages_image_processing_failed', 'The image attachment could not be decoded.');
  const tiff = image.TIFFRepresentation;
  if (isNil(tiff)) fail('messages_image_processing_failed', 'The image attachment could not be decoded.');
  const bitmap = $.NSBitmapImageRep.imageRepWithData(tiff);
  if (isNil(bitmap)) fail('messages_image_processing_failed', 'The image attachment could not be decoded.');
  const png = bitmap.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $.NSDictionary.dictionary);
  if (isNil(png)) fail('messages_image_processing_failed', 'The image attachment could not be encoded.');
  return {mime_type: 'image/png', data_base64: plain(png.base64EncodedStringWithOptions(0))};
}

function send(request) {
  const app = Application('com.apple.MobileSMS');
  let target;
  let handles = [];
  if (request.chat_guid) {
    const chats = app.chats.whose({id: request.chat_guid})();
    if (!chats.length) fail('messages_chat_not_found', 'The message chat was not found.');
    target = chats[0];
    handles = target.participants().map(function (participant) { return participant.handle(); });
  } else {
    handles = request.recipients;
    {
      const accounts = app.accounts.whose({serviceType: 'iMessage', enabled: true})();
      if (!accounts.length) fail('messages_account_unavailable', 'No enabled iMessage account is available for this new conversation.');
      const account = accounts[0];
      if (handles.length === 1) {
        target = account.participants.byName(handles[0]);
      } else {
        const participants = handles.map(function (handle) { return account.participants.byName(handle); });
        target = app.Chat({participants: participants});
        app.chats.push(target);
      }
    }
  }
  let submitted = false;
  try {
    if (request.text !== undefined) {
      app.send(request.text, {to: target});
      submitted = true;
    }
    request.attachments.forEach(function (path) {
      app.send(Path(path), {to: target});
      submitted = true;
    });
  } catch (error) {
    if (submitted || Number(error.errorNumber || error.number) === -1712) {
      fail('messages_send_outcome_unknown', 'Message content may have been submitted; do not retry automatically.', error);
    }
    throw error;
  }
  const result = {sent: true, status: 'submitted', recipients: handles,
    attachments: request.attachments, text: request.text || ''};
  if (request.chat_guid) result.chat_guid = request.chat_guid;
  else {
    const normalized = handles.map(normalizedHandle);
    const chats = app.chats();
    for (let index = 0; index < chats.length; index++) {
      const participants = chats[index].participants().map(function (participant) {
        return normalizedHandle(participant.handle());
      });
      if (participants.length === normalized.length && normalized.every(function (handle) {
        return participants.indexOf(handle) >= 0;
      })) { result.chat_guid = chats[index].id(); break; }
    }
  }
  return result;
}

function run() {
  let operation = "unknown";
  try {
    const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    const input = plain($.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding));
    const request = JSON.parse(input);
    operation = request.operation;
    let result;
    switch (request.operation) {
      case 'decode_bodies': result = decodeBodies(request.bodies); break;
      case 'local_timezone': result = plain($.NSTimeZone.localTimeZone.name); break;
      case 'permission_status':
        ObjC.import('Contacts');
        result = {contacts: contactAuthorizationStatus(), full_disk_access: Boolean($.NSFileManager.defaultManager.isReadableFileAtPath($('/Library/Preferences/com.apple.TimeMachine.plist')))};
        break;
      case 'resolve_contacts': result = resolveContacts(request.query); break;
      case 'request_contacts_access': result = requestContactsAccess(request.timeout_seconds); break;
      case 'decode_image': result = decodeImage(request.path); break;
      case 'send': result = send(request); break;
      default: fail('invalid_messages_operation', 'Unknown native Messages operation.');
    }
    return JSON.stringify({ok: true, result: result});
  } catch (error) {
    let code = error.messagesCode;
    if (!code && Number(error.errorNumber) === -1743) code = 'messages_automation_permission_required';
    return JSON.stringify({ok: false, error: {code: code || 'messages_bridge_failed',
      message: error.messagesCode ? error.message : 'The system Messages operation failed.',
      operation: operation, error_type: ['Error', 'TypeError', 'ReferenceError', 'RangeError'].indexOf(error.name) >= 0 ? error.name : 'NativeError',
      error_number: Number.isFinite(Number(error.errorNumber)) ? Number(error.errorNumber) : null,
      diagnostic: String(error.diagnostic || error.message || '')}});
  }
}
