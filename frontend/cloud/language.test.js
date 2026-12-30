import test from 'node:test';
import assert from 'node:assert/strict';
import {LANGUAGE_KEY, LANGUAGES, normalLanguage, readLanguage, getLanguage, setLanguage, subscribeLanguage, translate, uiMessage} from '../src/i18n/languageStore.js';
import dictionary from '../src/i18n/translations.json' with {type:'json'};

test('complete English, Marathi and Hindi interface catalog',()=>{
  assert.deepEqual(LANGUAGES.map(l=>l.id),['en','mr','hi']);
  for(const [english, localized] of Object.entries(dictionary)){
    assert.ok(english);assert.equal(localized.length,2);
    assert.ok(localized.every(v=>typeof v==='string'&&v.trim()));
  }
  assert.equal(translate('Case Library','en'),'Case Library');
  assert.equal(translate('Case Library','mr'),'प्रकरण संग्रह');
  assert.equal(translate('Case Library','hi'),'मामला संग्रह');
  assert.equal(translate('Ask anything...','mr'),'काहीही विचारा...');
  assert.equal(translate('Ask AI','hi'),'AI से पूछें');
  assert.equal(translate('Case 56/2024 - Nila Horizon Foods Private Limited','mr'),'Case 56/2024 - Nila Horizon Foods Private Limited');
  assert.equal(translate('sample.pdf','hi'),'sample.pdf');
  assert.equal(translate('Hello, my question is original.','mr'),'Hello, my question is original.');
  assert.equal(translate('  Save  ','hi'),'  सहेजें  ');
});

test('language change persists, notifies current subscribers, and rejects unknown languages',()=>{
  const originalStorage=globalThis.localStorage;const data={};
  Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{getItem:key=>data[key]??null,setItem:(key,value)=>{data[key]=value}}});
  let updates=0;const unsubscribe=subscribeLanguage(()=>updates++);
  try{
    setLanguage('mr');assert.equal(getLanguage(),'mr');assert.equal(data[LANGUAGE_KEY],'mr');
    assert.equal(readLanguage(globalThis.localStorage),'mr');assert.equal(updates,1);
    assert.equal(uiMessage('Could not complete your request. Please retry.'),'तुमची विनंती पूर्ण झाली नाही. पुन्हा प्रयत्न करा.');
    setLanguage('hi');assert.equal(updates,2);assert.equal(getLanguage(),'hi');
    setLanguage('xx');assert.equal(getLanguage(),'hi');assert.equal(updates,2);
    assert.equal(normalLanguage('xx'),'en');
    assert.equal(readLanguage({getItem(){throw Error('blocked')}}),'en');
    unsubscribe();setLanguage('en');assert.equal(updates,2);
  }finally{unsubscribe();setLanguage('en');Object.defineProperty(globalThis,'localStorage',{configurable:true,value:originalStorage})}
});
